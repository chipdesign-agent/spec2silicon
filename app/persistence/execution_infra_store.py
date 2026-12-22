"""Execution Infrastructure MySQL Store。

将内存中的 Environment/Instance/Lease 持久化到 MySQL。
内存实现用于开发和测试，MySQL 实现用于生产。

Environment 侧额外提供 :func:`resolve_environments` / :func:`resolve_environment`
两条读取口：有库以库为准，没库才给内置示例，并且**必须把来源标出去**。
Instance / Lease 两侧仍是纯内存口径，未接线。
"""
from __future__ import annotations

import contextlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Literal

from app.errors import ChipDesignError, ConflictError, StorageBackendError
from app.persistence.platform_db import PlatformDatabase
from app.sandbox.environment import (
    EnvironmentStatus,
    ExecutionEnvironment,
    ToolchainManifest,
    ToolVersion,
    create_builtin_environments,
)
from app.sandbox.instance import InstanceState, SandboxInstance, StateTransition
from app.sandbox.leases import FencingDecision, SandboxLease, SandboxLeaseState


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _naive(dt: datetime) -> datetime:
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


# ---------------------------------------------------------------------------
# Environment Store
# ---------------------------------------------------------------------------


class EnvironmentStore:
    """MySQL 持久化的执行环境注册表。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        # platform_execution_environments 由统一迁移集建表，因此走统一校验；
        # 与 workflow_store / execution_store 等现役 unified store 保持一致。
        self._db.ensure_unified_schema()

    def register(self, env: ExecutionEnvironment) -> None:
        """注册一个环境版本。"""
        with self._db.transaction() as conn:
            # 检查版本不重复
            existing = self._db.fetch_one(
                conn,
                "SELECT version FROM platform_execution_environments "
                "WHERE environment_id = %s AND version = %s",
                (env.environment_id, env.version),
            )
            if existing:
                raise ConflictError(
                    f"环境 {env.environment_id} 版本 {env.version} 已存在"
                )
            self._db.execute(
                conn,
                "INSERT INTO platform_execution_environments "
                "(environment_id, name, description, runtime_type, image_reference, "
                " image_digest, toolchain_json, capability_bindings_json, "
                " resource_profile_id, security_profile_id, version, status, "
                " created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    env.environment_id,
                    env.name,
                    env.description,
                    env.runtime_type,
                    env.image_reference,
                    env.image_digest,
                    json.dumps(
                        {"tools": [t.model_dump(mode="json") for t in env.toolchain.tools]},
                        ensure_ascii=False,
                    ),
                    json.dumps(list(env.capability_bindings), ensure_ascii=False),
                    env.resource_profile_id,
                    env.security_profile_id,
                    env.version,
                    env.status.value,
                    _naive(env.created_at),
                    _naive(env.updated_at),
                ),
            )

    def get(self, environment_id: str, version: int | None = None) -> ExecutionEnvironment | None:
        """获取环境。version=None 时返回最新活跃版本。"""
        with self._db.connection() as conn:
            if version is not None:
                row = self._db.fetch_one(
                    conn,
                    "SELECT * FROM platform_execution_environments "
                    "WHERE environment_id = %s AND version = %s",
                    (environment_id, version),
                )
            else:
                row = self._db.fetch_one(
                    conn,
                    "SELECT * FROM platform_execution_environments "
                    "WHERE environment_id = %s AND status = 'active' "
                    "ORDER BY version DESC LIMIT 1",
                    (environment_id,),
                )
        return None if row is None else self._to_env(row)

    def list_environments(self) -> list[ExecutionEnvironment]:
        """列出所有环境的最新活跃版本。"""
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT e.* FROM platform_execution_environments e "
                "INNER JOIN ("
                "  SELECT environment_id, MAX(version) as max_ver "
                "  FROM platform_execution_environments "
                "  WHERE status = 'active' "
                "  GROUP BY environment_id"
                ") latest ON e.environment_id = latest.environment_id "
                "   AND e.version = latest.max_ver "
                "ORDER BY e.environment_id",
            )
        return [self._to_env(row) for row in rows]

    def find_by_capability(self, capability: str) -> list[ExecutionEnvironment]:
        """查找提供指定 Capability 的所有活跃环境。"""
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_execution_environments "
                "WHERE status = 'active' "
                "  AND JSON_CONTAINS(capability_bindings_json, %s)",
                (json.dumps(capability),),
            )
        return [self._to_env(row) for row in rows]

    def find_by_tool(self, tool_name: str) -> list[ExecutionEnvironment]:
        """查找包含指定工具的所有活跃环境。"""
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_execution_environments "
                "WHERE status = 'active' "
                "  AND JSON_SEARCH(toolchain_json, 'one', %s, NULL, '$.tools[*].name') IS NOT NULL",
                (tool_name,),
            )
        return [self._to_env(row) for row in rows]

    def _to_env(self, row: dict) -> ExecutionEnvironment:
        toolchain_data = json.loads(row["toolchain_json"])
        tools = tuple(
            ToolVersion(**t) for t in toolchain_data.get("tools", [])
        )
        return ExecutionEnvironment(
            environment_id=row["environment_id"],
            name=row["name"],
            description=row["description"],
            runtime_type=row["runtime_type"],
            image_reference=row["image_reference"],
            image_digest=row["image_digest"],
            toolchain=ToolchainManifest(tools=tools),
            capability_bindings=tuple(json.loads(row["capability_bindings_json"])),
            resource_profile_id=row["resource_profile_id"],
            security_profile_id=row["security_profile_id"],
            version=row["version"],
            status=EnvironmentStatus(row["status"]),
            created_at=_aware(row["created_at"]),
            updated_at=_aware(row["updated_at"]),
        )


# ---------------------------------------------------------------------------
# 读取收口：库优先，兜底必须留痕
# ---------------------------------------------------------------------------

#: 三种来源含义不同，调用方（含 API 响应）必须原样透出，不得合并成"反正都有数据"。
EnvironmentSource = Literal["mysql", "builtin_no_db", "builtin_empty"]


@contextlib.contextmanager
def _storage_gate(action: str) -> Iterator[None]:
    """存储层故障一律转 :class:`StorageBackendError` 抛出，**绝不降级成"没有环境"**。

    静默吞异常会让"MySQL 挂了"被读成"注册表本来就是那几个内置示例"，即把故障
    伪装成正常结果。已是项目内异常的（含配置/迁移错误）原样上抛，保留 code。
    """
    try:
        yield
    except ChipDesignError:
        raise
    except Exception as exc:  # noqa: BLE001 - 驱动异常种类取决于后端实现
        raise StorageBackendError(
            f"{action}：{type(exc).__name__}: {exc}", action=action
        ) from exc


def _match_builtin(environment_id: str, *, version: int | None = None) -> ExecutionEnvironment | None:
    """在内置示例里取一条，选择语义对齐 :meth:`EnvironmentStore.get`。"""
    candidates = [
        e for e in create_builtin_environments() if e.environment_id == environment_id
    ]
    if version is not None:
        return next((e for e in candidates if e.version == version), None)
    active = [e for e in candidates if e.status is EnvironmentStatus.ACTIVE]
    return max(active, key=lambda e: e.version, default=None)


def resolve_environments(
    database: PlatformDatabase | None,
) -> tuple[EnvironmentSource, list[ExecutionEnvironment]]:
    """给出"当前该被相信的那份环境清单"，并说明它从哪来。

    - ``mysql``：平台库里有活跃环境，以库为准（生产口径）。
    - ``builtin_no_db``：没有数据库上下文，只能给代码内置的示例定义。
    - ``builtin_empty``：库可读但一条活跃记录都没有，回退内置示例。

    后两种返回值来自 :func:`create_builtin_environments`，是**示例而非事实**
    （``image_digest`` 仍是全零占位），所以必须带 ``source`` 一起给调用方。
    存储异常抛 :class:`~app.errors.StorageBackendError`，不静默降级。
    """
    if database is None:
        return "builtin_no_db", create_builtin_environments()
    with _storage_gate("读取执行环境注册表失败"):
        envs = EnvironmentStore(database).list_environments()
    if not envs:
        return "builtin_empty", create_builtin_environments()
    return "mysql", envs


def resolve_environment(
    database: PlatformDatabase | None,
    environment_id: str,
    *,
    version: int | None = None,
) -> tuple[EnvironmentSource, ExecutionEnvironment | None]:
    """单条查找，来源口径与 :func:`resolve_environments` 完全一致。

    库里没命中时先分两种情形：表里还有别的环境 → 这个 id 确实未登记，返回
    ``("mysql", None)`` 让调用方给 404；整表为空 → 才允许内置示例兜底，并把
    来源标成 ``builtin_empty``。
    """
    if database is None:
        return "builtin_no_db", _match_builtin(environment_id, version=version)
    with _storage_gate(f"读取执行环境 {environment_id} 失败"):
        store = EnvironmentStore(database)
        env = store.get(environment_id, version=version)
        if env is not None:
            return "mysql", env
        peers = store.list_environments()
    if peers:
        return "mysql", None
    return "builtin_empty", _match_builtin(environment_id, version=version)


# ---------------------------------------------------------------------------
# Instance Store
# ---------------------------------------------------------------------------


class InstanceStore:
    """MySQL 持久化的 SandboxInstance 存储。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def save(self, instance: SandboxInstance) -> None:
        """保存或更新实例。"""
        with self._db.transaction() as conn:
            existing = self._db.fetch_one(
                conn,
                "SELECT instance_id FROM platform_sandbox_instances WHERE instance_id = %s",
                (instance.instance_id,),
            )
            if existing:
                self._db.execute(
                    conn,
                    "UPDATE platform_sandbox_instances SET "
                    "state=%s, container_id=%s, container_name=%s, "
                    "history_json=%s, started_at=%s, finished_at=%s, "
                    "last_heartbeat_at=%s, exit_code=%s, failure_reason=%s "
                    "WHERE instance_id=%s",
                    (
                        instance.state.value,
                        instance.container_id,
                        instance.container_name,
                        json.dumps(
                            [t.model_dump(mode="json") for t in instance.history],
                            ensure_ascii=False,
                        ),
                        _naive(instance.started_at),
                        _naive(instance.finished_at),
                        _naive(instance.last_heartbeat_at),
                        instance.exit_code,
                        instance.failure_reason,
                        instance.instance_id,
                    ),
                )
            else:
                self._db.execute(
                    conn,
                    "INSERT INTO platform_sandbox_instances "
                    "(instance_id, environment_id, environment_version, run_id, "
                    " attempt_id, job_id, container_id, container_name, state, "
                    " resource_profile_id, security_profile_id, fencing_token, "
                    " history_json, created_at, started_at, finished_at, "
                    " last_heartbeat_at, exit_code, failure_reason) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        instance.instance_id,
                        instance.environment_id,
                        instance.environment_version,
                        instance.run_id,
                        instance.attempt_id,
                        instance.job_id,
                        instance.container_id,
                        instance.container_name,
                        instance.state.value,
                        instance.resource_profile_id,
                        instance.security_profile_id,
                        instance.fencing_token,
                        json.dumps(
                            [t.model_dump(mode="json") for t in instance.history],
                            ensure_ascii=False,
                        ),
                        _naive(instance.created_at),
                        _naive(instance.started_at),
                        _naive(instance.finished_at),
                        _naive(instance.last_heartbeat_at),
                        instance.exit_code,
                        instance.failure_reason,
                    ),
                )

    def get(self, instance_id: str) -> SandboxInstance | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_sandbox_instances WHERE instance_id = %s",
                (instance_id,),
            )
        return None if row is None else self._to_instance(row)

    def list_active(self) -> list[SandboxInstance]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_sandbox_instances "
                "WHERE state IN ('pending', 'provisioning', 'ready', 'running', 'terminating') "
                "ORDER BY created_at",
            )
        return [self._to_instance(row) for row in rows]

    def list_lost(self) -> list[SandboxInstance]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_sandbox_instances "
                "WHERE state = 'lost' ORDER BY created_at",
            )
        return [self._to_instance(row) for row in rows]

    def _to_instance(self, row: dict) -> SandboxInstance:
        history_data = json.loads(row["history_json"])
        history = tuple(
            StateTransition(
                from_state=InstanceState(h["from_state"]),
                to_state=InstanceState(h["to_state"]),
                timestamp=_aware(datetime.fromisoformat(h["timestamp"])),
                reason=h.get("reason", ""),
                actor=h.get("actor", ""),
            )
            for h in history_data
        )
        return SandboxInstance(
            instance_id=row["instance_id"],
            environment_id=row["environment_id"],
            environment_version=row["environment_version"],
            run_id=row["run_id"],
            attempt_id=row["attempt_id"],
            job_id=row["job_id"],
            container_id=row["container_id"],
            container_name=row["container_name"],
            state=InstanceState(row["state"]),
            resource_profile_id=row["resource_profile_id"],
            security_profile_id=row["security_profile_id"],
            fencing_token=row["fencing_token"],
            history=history,
            created_at=_aware(row["created_at"]),
            started_at=_aware(row["started_at"]),
            finished_at=_aware(row["finished_at"]),
            last_heartbeat_at=_aware(row["last_heartbeat_at"]),
            exit_code=row["exit_code"],
            failure_reason=row["failure_reason"],
        )


# ---------------------------------------------------------------------------
# Lease Store (MySQL)
# ---------------------------------------------------------------------------


class MySQLSandboxLeaseStore:
    """MySQL 持久化的沙箱租约存储。"""

    def __init__(self, database: PlatformDatabase, *, ttl_s: int = 120) -> None:
        self._db = database
        self._db.ensure_schema()
        self._ttl_s = ttl_s

    def acquire(
        self,
        *,
        instance_id: str,
        worker_id: str,
        fencing_token: int,
        now: datetime | None = None,
    ) -> SandboxLease:
        moment = now or datetime.now(UTC)
        expires = moment + __import__("datetime").timedelta(seconds=self._ttl_s)
        lease_id = f"slease-{__import__('uuid').uuid4().hex[:16]}"

        with self._db.transaction() as conn:
            # 检查是否已有活跃租约
            existing = self._db.fetch_one(
                conn,
                "SELECT lease_id FROM platform_sandbox_leases "
                "WHERE instance_id = %s AND state = 'active' AND expires_at > %s",
                (instance_id, _naive(moment)),
            )
            if existing:
                raise ConflictError("实例已有活跃租约", instance_id=instance_id)

            # 表列无 DEFAULT（声明式布局的形状核验要求），result_submitted 必须显式给值。
            self._db.execute(
                conn,
                "INSERT INTO platform_sandbox_leases "
                "(lease_id, instance_id, worker_id, fencing_token, state, "
                " acquired_at, heartbeat_at, expires_at, result_submitted) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    lease_id, instance_id, worker_id, fencing_token,
                    SandboxLeaseState.ACTIVE.value,
                    _naive(moment), _naive(moment), _naive(expires), 0,
                ),
            )

        return SandboxLease(
            lease_id=lease_id,
            instance_id=instance_id,
            worker_id=worker_id,
            fencing_token=fencing_token,
            acquired_at=moment,
            heartbeat_at=moment,
            expires_at=expires,
        )

    def get_for_instance(self, instance_id: str) -> SandboxLease | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_sandbox_leases "
                "WHERE instance_id = %s AND state IN ('active', 'expired') "
                "ORDER BY acquired_at DESC LIMIT 1",
                (instance_id,),
            )
        return None if row is None else self._to_lease(row)

    def check_fencing(
        self,
        *,
        instance_id: str,
        worker_id: str,
        fencing_token: int,
    ) -> FencingDecision:
        lease = self.get_for_instance(instance_id)
        now = datetime.now(UTC)

        if lease is None:
            return FencingDecision(accepted=False, reason="实例无租约", submitted_token=fencing_token)
        if lease.state != SandboxLeaseState.ACTIVE:
            return FencingDecision(
                accepted=False,
                reason=f"租约状态: {lease.state.value}",
                current_token=lease.fencing_token,
                submitted_token=fencing_token,
            )
        if lease.expires_at <= now:
            return FencingDecision(
                accepted=False,
                reason="租约已过期",
                current_token=lease.fencing_token,
                submitted_token=fencing_token,
            )
        if lease.worker_id != worker_id:
            return FencingDecision(
                accepted=False,
                reason="worker 不匹配",
                current_token=lease.fencing_token,
                submitted_token=fencing_token,
            )
        if fencing_token != lease.fencing_token:
            return FencingDecision(
                accepted=False,
                reason="fencing token 不匹配",
                current_token=lease.fencing_token,
                submitted_token=fencing_token,
            )
        if lease.result_submitted:
            return FencingDecision(
                accepted=False,
                reason="结果已提交",
                current_token=lease.fencing_token,
                submitted_token=fencing_token,
            )
        return FencingDecision(accepted=True, current_token=lease.fencing_token, submitted_token=fencing_token)

    def _to_lease(self, row: dict) -> SandboxLease:
        return SandboxLease(
            lease_id=row["lease_id"],
            instance_id=row["instance_id"],
            worker_id=row["worker_id"],
            fencing_token=row["fencing_token"],
            state=SandboxLeaseState(row["state"]),
            acquired_at=_aware(row["acquired_at"]),
            heartbeat_at=_aware(row["heartbeat_at"]),
            expires_at=_aware(row["expires_at"]),
            released_at=_aware(row["released_at"]),
            result_submitted=bool(row["result_submitted"]),
            result_fencing_token=row["result_fencing_token"],
        )
