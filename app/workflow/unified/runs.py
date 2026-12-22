"""逻辑 Run、固定工作流和绑定的 MySQL 事务入口。"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pymysql

from app.design.binding import BindingStore, RunDesignBinding, build_binding
from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.service import RevisionSnapshot
from app.errors import (
    ArtifactIntegrityError,
    ConfigurationError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.artifacts import ArtifactRef
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import ClampEntry
from app.security.scope import SUBJECT_PATTERN, ResourceScope
from app.storage.artifact_store import sha256_of
from app.verification.plan_models import PlanInputPin
from app.verification.task_models import VerificationContext
from app.verification.task_store import VerificationTaskStore
from app.workflow.unified.input_pin import UNBOUND_REASONS, RunInputPin, pin_managed_run
from app.workflow.unified.input_pin_store import RunInputPinStore
from app.workflow.unified.models import Contract, LaunchSpec, LogicalRun, RunState, Stage, StageState, Workflow
from app.workflow.unified.outbox import intent_for, persist_pending


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _run(row: dict[str, Any]) -> LogicalRun:
    scope = ResourceScope.model_validate_json(row["scope_json"])
    if scope.scope_key != row["scope_key"] or not scope.executable:
        raise ArtifactIntegrityError("逻辑 Run 作用域与已登记键不一致")
    configuration = json.loads(row["configuration_json"])
    if not isinstance(configuration, dict) or configuration.keys() != {"overrides", "top_module"}:
        raise ArtifactIntegrityError("逻辑 Run 配置投影不合法")
    manifest = row["manifest_ref_json"]
    return LogicalRun(
        run_id=row["run_id"], scope=scope, design_id=row["design_id"], design_revision_id=row["design_revision_id"],
        snapshot_hash=row["snapshot_hash"], binding_checksum=row["binding_checksum"],
        workflow_id=row["workflow_id"], workflow_version=row["workflow_version"],
        workflow_sha256=row["workflow_sha256"],
        spec=LaunchSpec.model_validate({
            "runtime_profile": row["runtime_profile"], "runtime_profile_version": row["runtime_profile_version"],
            "approved_toolchain": json.loads(row["approved_toolchain_json"]),
            "requested_resources": json.loads(row["requested_resources_json"]),
            "approved_resources": json.loads(row["approved_resources_json"]), **configuration,
        }),
        actor=row["actor"], state=row["state"], generation=row["generation"], created_at=_aware(row["created_at"]),
        finished_at=_aware(row["finished_at"]), cancel_requested_at=_aware(row["cancel_requested_at"]),
        manifest=None if manifest is None else ArtifactRef.model_validate_json(manifest),
        verification_task_id=row.get("verification_task_id"),
        verification_plan_version_id=row.get("verification_plan_version_id"),
        verification_plan_version=row.get("verification_plan_version"),
        verification_plan_checksum=row.get("verification_plan_checksum"),
    )


def read_workflow(database: PlatformDatabase, conn: Any, run: LogicalRun) -> Workflow:
    row = database.fetch_one(
        conn, "SELECT workflow_sha256,definition_json FROM platform_unified_workflows "
        "WHERE workflow_id=%s AND version=%s", (run.workflow_id, run.workflow_version),
    )
    if row is None or row["workflow_sha256"] != run.workflow_sha256:
        raise ArtifactIntegrityError("运行缺失固定的 Workflow 版本")
    try:
        workflow = Workflow.model_validate_json(row["definition_json"])
    except ValueError as exc:
        raise ArtifactIntegrityError("固定的 Workflow 定义无法解析") from exc
    if (workflow.workflow_id, workflow.version, workflow.checksum) != (
        run.workflow_id, run.workflow_version, run.workflow_sha256,
    ):
        raise ArtifactIntegrityError("固定的 Workflow 定义摘要不一致")
    return workflow


def _scoped_run(row: dict[str, Any], scope: ResourceScope) -> LogicalRun:
    run = _run(row)
    if run.scope != scope:
        raise ResourceNotFoundError("逻辑 Run 不存在")
    return run


class WorkspaceOverview(Contract):
    designs: int
    revisions: int
    runs: int
    active_runs: int
    confirmed_passed: int
    confirmed_failed: int
    success_rate: float | None
    in_progress: tuple[LogicalRun, ...]
    recent_failures: tuple[LogicalRun, ...]
    recent_results: tuple[LogicalRun, ...]


_ACTIVE = "r.state IN ('QUEUED','RUNNING','CANCELING')"
_FAILURE = "r.state IN ('FAILED','BLOCKED','TIMEOUT')"
# 已发布的当前代次；旧 schema v1 的成功记录只有原指针。
_PUBLISHED = (
    "r.finished_at IS NOT NULL AND r.manifest_ref_json IS NOT NULL AND ("
    "EXISTS (SELECT 1 FROM platform_unified_run_manifests m WHERE m.run_id=r.run_id "
    "AND m.scope_key=r.scope_key AND m.generation=r.generation AND m.state=r.state "
    "AND CAST(m.ref_json AS BINARY)=CAST(r.manifest_ref_json AS BINARY)) OR "
    "(r.state='PASSED' AND NOT EXISTS (SELECT 1 FROM platform_unified_run_manifests m "
    "WHERE m.run_id=r.run_id)))"
)
_NATIVE_FAILURE = (
    "r.state='FAILED' AND EXISTS (SELECT 1 FROM platform_unified_stage_publications p "
    "JOIN platform_unified_stages s ON s.run_id=p.run_id AND s.stage_id=p.stage_id AND s.state='FAILED' "
    "JOIN platform_unified_stage_jobs sj ON sj.run_id=p.run_id AND sj.stage_id=p.stage_id AND sj.job_id=p.job_id "
    "JOIN platform_jobs j ON j.job_id=p.job_id AND j.scope_key=p.scope_key AND j.fencing_token=p.fencing_token "
    "JOIN platform_attempts a ON a.attempt_id=p.attempt_id AND a.job_id=j.job_id "
    "AND a.attempt=j.attempt AND a.fencing_token=p.fencing_token AND a.outcome='FAILED' "
    "WHERE p.run_id=r.run_id AND p.scope_key=r.scope_key AND p.snapshot_hash=r.snapshot_hash "
    "AND j.state='FINISHED' AND j.outcome='FAILED' AND a.state='FINISHED')"
)


@dataclass(frozen=True)
class Submission:
    run: LogicalRun
    created: bool
    clamped: dict[str, ClampEntry] = field(default_factory=dict)


@dataclass(frozen=True)
class ReportEntry:
    """一行已发布报告：Run 权威指针 + 清单登记时间（账本缺失时为 None）。"""

    run: LogicalRun
    published_at: datetime | None


@dataclass(frozen=True)
class ReportQuery:
    """服务端报告过滤；``states`` 只接受 ``RunState`` 枚举值。"""

    states: tuple[str, ...] = ()
    design_id: str | None = None
    workflow_id: str | None = None
    query: str | None = None
    oldest_first: bool = False
    after_created_at: datetime | None = None
    after_run_id: str | None = None
    limit: int = 50


@dataclass(frozen=True)
class ReportPage:
    items: tuple[ReportEntry, ...]
    total: int
    next_created_at: datetime | None = None
    next_run_id: str | None = None


@dataclass(frozen=True)
class RunQuery:
    """服务端 Run 过滤；``states`` 只接受 ``RunState`` 枚举值。"""

    states: tuple[str, ...] = ()
    design_id: str | None = None
    workflow_id: str | None = None
    query: str | None = None
    oldest_first: bool = False
    after_created_at: datetime | None = None
    after_run_id: str | None = None
    limit: int = 50


@dataclass(frozen=True)
class RunPage:
    items: tuple[LogicalRun, ...]
    total: int
    next_created_at: datetime | None = None
    next_run_id: str | None = None


def _like(term: str) -> str:
    """转义 LIKE 的通配符，避免查询串把过滤条件扩成全表匹配。"""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class LogicalRunStore:
    def __init__(
        self, database: PlatformDatabase, *, verification_tasks: VerificationTaskStore | None = None
    ) -> None:
        RevisionLedgerStore(database)
        self._db = database
        self._bindings = BindingStore(database)
        self._verification_tasks = verification_tasks
        self._input_pins = RunInputPinStore(database)

    def input_pin(self, *, scope: ResourceScope, run_id: str) -> RunInputPin | None:
        """返回 Run 的冻结输入；unified_16 之前的历史 Run 没有这行，返回 ``None``。"""

        return self._input_pins.get(scope=scope, run_id=run_id)

    def input_pins_for_plan(
        self, *, scope: ResourceScope, plan_version_id: str, limit: int = 50
    ) -> Sequence[RunInputPin]:
        """某个 Plan 版本被哪些 Run 用过：草稿后续改版不得改写这些已冻结的副本。"""

        return self._input_pins.list_for_plan(scope=scope, plan_version_id=plan_version_id, limit=limit)

    def get(self, *, scope: ResourceScope, run_id: str) -> LogicalRun | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, "SELECT * FROM platform_unified_runs WHERE scope_key=%s AND run_id=%s",
                                     (scope.scope_key, run_id))
        return None if row is None else _scoped_run(row, scope)

    def list(self, *, scope: ResourceScope, limit: int = 50) -> tuple[LogicalRun, ...]:
        if not scope.executable or not 1 <= limit <= 100:
            raise InvalidRequestError("必须指定工作区与有效的 Run 列表上限")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT * FROM platform_unified_runs WHERE scope_key=%s "
                "ORDER BY created_at DESC, run_id DESC LIMIT %s", (scope.scope_key, limit),
            )
        return tuple(_scoped_run(row, scope) for row in rows)

    def page(self, *, scope: ResourceScope, request: RunQuery) -> RunPage:
        """Run 列表在数据库内过滤与 keyset 翻页：design 收窄不再靠前端翻 100 条本地筛。

        游标是 ``(created_at, run_id)`` 而不用 offset，避免写入并发时跳页；
        ``total`` 只对过滤条件恒定、与游标无关，调用方可据此校验是否漏页。
        """
        if not scope.executable or not 1 <= request.limit <= 100:
            raise InvalidRequestError("必须指定工作区与有效的 Run 列表上限")
        if (request.after_created_at is None) != (request.after_run_id is None):
            raise InvalidRequestError("Run 游标必须同时给出时间与 Run 主键")
        states = tuple(dict.fromkeys(request.states))
        if not set(states) <= {state.value for state in RunState}:
            raise InvalidRequestError("Run 状态过滤包含未登记的运行状态")
        where = ["scope_key=%s"]
        params: list[object] = [scope.scope_key]
        if states:
            where.append(f"state IN ({','.join(['%s'] * len(states))})")
            params.extend(states)
        for column, value in (("design_id", request.design_id), ("workflow_id", request.workflow_id)):
            if value is not None:
                where.append(f"{column}=%s")
                params.append(value)
        if request.query:
            where.append("(run_id LIKE %s OR design_id LIKE %s OR design_revision_id LIKE %s "
                         "OR workflow_id LIKE %s)")
            params.extend([_like(request.query)] * 4)
        # 游标之前的条件才是「过滤」：total 必须对同一组过滤恒定，否则越翻总量越小。
        filter_clause = " AND ".join(where)
        filter_params = tuple(params)
        if request.after_created_at is not None and request.after_run_id is not None:
            moment = request.after_created_at.astimezone(UTC).replace(tzinfo=None)
            strict = ">" if request.oldest_first else "<"
            where.append(f"(created_at{strict}%s OR (created_at=%s AND run_id{strict}%s))")
            params.extend([moment, moment, request.after_run_id])
        order = "ASC" if request.oldest_first else "DESC"
        clause = " AND ".join(where)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, f"SELECT * FROM platform_unified_runs WHERE {clause} "
                f"ORDER BY created_at {order},run_id {order} LIMIT %s",
                (*params, request.limit + 1),
            )
            total = self._db.fetch_one(
                conn, f"SELECT COUNT(*) AS total FROM platform_unified_runs WHERE {filter_clause}",
                filter_params,
            )
        if total is None:
            raise StorageBackendError("无法统计工作区 Run 总量")
        items = tuple(_scoped_run(row, scope) for row in rows[: request.limit])
        last = rows[len(items) - 1] if len(rows) > len(items) and items else None
        return RunPage(
            items=items, total=total["total"],
            next_created_at=None if last is None else _aware(last["created_at"]),
            next_run_id=None if last is None else last["run_id"],
        )

    def list_for_task(
        self, *, scope: ResourceScope, design_id: str, task_id: str, limit: int = 50
    ) -> tuple[LogicalRun, ...]:
        """Task 历史在数据库内精确过滤，不借用工作区全量列表。"""

        if not scope.executable or not 1 <= limit <= 100:
            raise InvalidRequestError("必须指定工作区与有效的 Task Run 列表上限")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT * FROM platform_unified_runs "
                "WHERE scope_key=%s AND design_id=%s AND verification_task_id=%s "
                "ORDER BY created_at DESC,run_id DESC LIMIT %s",
                (scope.scope_key, design_id, task_id, limit),
            )
        return tuple(_scoped_run(row, scope) for row in rows)

    def list_reports(self, *, scope: ResourceScope, request: ReportQuery) -> ReportPage:
        """报告索引只在数据库内过滤与翻页：``limit`` 不再等价于“最近 N 条 Run”。

        只列出有权威清单指针的终态 Run（与 Overview 的 ``_PUBLISHED`` 同口径），
        翻页使用 ``(created_at, run_id)`` keyset，不用 offset，避免写入并发时跳页。
        ``total`` 是过滤命中的总量，与游标无关，调用方可据此校验是否漏页。
        """
        if not scope.executable or not 1 <= request.limit <= 100:
            raise InvalidRequestError("必须指定工作区与有效的报告列表上限")
        if (request.after_created_at is None) != (request.after_run_id is None):
            raise InvalidRequestError("报告游标必须同时给出时间与 Run 主键")
        states = tuple(dict.fromkeys(request.states))
        if not set(states) <= {state.value for state in RunState}:
            raise InvalidRequestError("报告状态过滤包含未登记的运行状态")
        where = ["r.scope_key=%s", _PUBLISHED]
        params: list[object] = [scope.scope_key]
        if states:
            where.append(f"r.state IN ({','.join(['%s'] * len(states))})")
            params.extend(states)
        for column, value in (("r.design_id", request.design_id), ("r.workflow_id", request.workflow_id)):
            if value is not None:
                where.append(f"{column}=%s")
                params.append(value)
        if request.query:
            where.append("(r.run_id LIKE %s OR r.design_id LIKE %s OR r.design_revision_id LIKE %s "
                         "OR r.workflow_id LIKE %s)")
            params.extend([_like(request.query)] * 4)
        # 游标之前的条件才是「过滤」：total 必须对同一组过滤恒定，否则翻页越翻总数越小，
        # 调用方无法判断总量，也无法校验是否漏页。
        filter_clause = " AND ".join(where)
        filter_params = tuple(params)
        if request.after_created_at is not None and request.after_run_id is not None:
            moment = request.after_created_at.astimezone(UTC).replace(tzinfo=None)
            strict = ">" if request.oldest_first else "<"
            where.append(f"(r.created_at{strict}%s OR (r.created_at=%s AND r.run_id{strict}%s))")
            params.extend([moment, moment, request.after_run_id])
        order = "ASC" if request.oldest_first else "DESC"
        clause = " AND ".join(where)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT r.*,m.published_at FROM platform_unified_runs r "
                "LEFT JOIN platform_unified_run_manifests m ON m.run_id=r.run_id AND m.scope_key=r.scope_key "
                "AND m.generation=r.generation AND m.state=r.state "
                "AND CAST(m.ref_json AS BINARY)=CAST(r.manifest_ref_json AS BINARY) "
                f"WHERE {clause} ORDER BY r.created_at {order},r.run_id {order} LIMIT %s",
                (*params, request.limit + 1),
            )
            total = self._db.fetch_one(
                conn, f"SELECT COUNT(*) AS total FROM platform_unified_runs r WHERE {filter_clause}",
                filter_params,
            )
        if total is None:
            raise StorageBackendError("无法统计工作区报告总量")
        page = rows[: request.limit]
        has_more = len(rows) > len(page)
        entries = tuple(ReportEntry(_scoped_run(row, scope), _aware(row["published_at"])) for row in page)
        last = page[-1] if has_more and page else None
        return ReportPage(
            items=entries, total=total["total"],
            next_created_at=None if last is None else _aware(last["created_at"]),
            next_run_id=None if last is None else last["run_id"],
        )

    def overview(self, *, scope: ResourceScope, limit: int = 5) -> WorkspaceOverview:
        """从同一只读快照聚合；分页列表不影响计数，非工具判定失败不进入成功率。"""
        if not scope.executable or not 1 <= limit <= 20:
            raise InvalidRequestError("必须指定工作区与有效的 Overview 列表上限")
        designs_filter = "d.scope_key=%s AND d.owner_subject=%s AND d.status='active'"
        runs_filter = "r.scope_key=%s AND CAST(r.scope_json AS BINARY)=CAST(%s AS BINARY)"
        params = (scope.scope_key, scope.model_dump_json())
        with self._db.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            inventory = self._db.fetch_one(
                conn, "SELECT COUNT(DISTINCT d.design_id) AS designs, COUNT(v.design_revision_id) AS revisions "
                "FROM platform_designs d LEFT JOIN platform_unified_revisions v "
                f"ON v.design_id=d.design_id AND v.scope_key=d.scope_key WHERE {designs_filter}",
                (scope.scope_key, scope.owner),
            )
            counts = self._db.fetch_one(
                conn, f"SELECT COUNT(*) AS runs, COUNT(CASE WHEN {_ACTIVE} THEN 1 END) AS active_runs, "
                f"COUNT(CASE WHEN {_PUBLISHED} AND r.state='PASSED' THEN 1 END) AS confirmed_passed, "
                f"COUNT(CASE WHEN {_PUBLISHED} AND {_NATIVE_FAILURE} THEN 1 END) AS confirmed_failed "
                f"FROM platform_unified_runs r WHERE {runs_filter}", params,
            )

            def recent(predicate: str, order: str) -> tuple[LogicalRun, ...]:
                rows = self._db.fetch_all(
                    conn, f"SELECT r.* FROM platform_unified_runs r WHERE {runs_filter} AND ({predicate}) "
                    f"ORDER BY {order} DESC, r.run_id DESC LIMIT %s", (*params, limit),
                )
                return tuple(_scoped_run(row, scope) for row in rows)

            in_progress = recent(_ACTIVE, "r.created_at")
            recent_failures = recent(_FAILURE, "r.finished_at")
            recent_results = recent(_PUBLISHED, "r.finished_at")
        if inventory is None or counts is None:
            raise StorageBackendError("无法读取工作区运行聚合")
        passed = counts["confirmed_passed"]
        concluded = passed + counts["confirmed_failed"]
        return WorkspaceOverview(
            **inventory, **counts, success_rate=passed / concluded if concluded else None,
            in_progress=in_progress, recent_failures=recent_failures, recent_results=recent_results,
        )

    def workflow(self, run: LogicalRun) -> Workflow:
        with self._db.connection() as conn:
            return read_workflow(self._db, conn, run)

    def stages(self, *, scope: ResourceScope, run_id: str) -> tuple[Stage, ...]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT s.stage_id,s.position,s.stage_kind AS kind,s.state,s.reason,j.job_id "
                "FROM platform_unified_stages s JOIN platform_unified_runs r ON r.run_id=s.run_id "
                "LEFT JOIN platform_unified_stage_jobs j ON j.run_id=s.run_id AND j.stage_id=s.stage_id "
                "WHERE r.scope_key=%s AND r.run_id=%s ORDER BY s.position", (scope.scope_key, run_id),
            )
        return tuple(Stage.model_validate(row) for row in rows)

    def _by_key(self, scope: ResourceScope, actor: str, key: str) -> dict[str, Any] | None:
        with self._db.connection() as conn:
            return self._db.fetch_one(conn, "SELECT * FROM platform_unified_runs "
                                      "WHERE scope_key=%s AND actor=%s AND idempotency_key_sha256=%s",
                                      (scope.scope_key, actor, key))

    def regression_member(self, *, scope: ResourceScope, actor: str, key: str) -> LogicalRun | None:
        row = self._by_key(scope, actor, _idempotency_digest(key, regression=True))
        return None if row is None else _scoped_run(row, scope)

    def _replay(self, scope: ResourceScope, actor: str, key: str, checksum: str) -> Submission | None:
        row = self._by_key(scope, actor, key)
        if row is None:
            return None
        if row["request_sha256"] != checksum:
            raise ConflictError("Run 幂等键已用于其他运行请求")
        return Submission(_scoped_run(row, scope), False)

    def insert(self, *, binding: RunDesignBinding, workflow: Workflow, spec: LaunchSpec,
               key: str, checksum: str, pin: RunInputPin,
               verification: VerificationContext | None = None, authorization: dict[str, Any] | None = None) -> Submission:
        prior = self._replay(binding.scope, binding.created_by, key, checksum)
        if prior is not None:
            return prior
        try:
            with self._db.transaction() as conn:
                definition = _json(workflow.definition())
                self._db.execute(conn, "INSERT INTO platform_unified_workflows "
                                 "(workflow_id,version,workflow_sha256,definition_json) VALUES (%s,%s,%s,%s) "
                                 "ON DUPLICATE KEY UPDATE workflow_id=workflow_id",
                                 (workflow.workflow_id, workflow.version, workflow.checksum, definition))
                stored = self._db.fetch_one(
                    conn, "SELECT workflow_sha256,definition_json FROM platform_unified_workflows "
                    "WHERE workflow_id=%s AND version=%s FOR UPDATE", (workflow.workflow_id, workflow.version),
                )
                if stored != {"workflow_sha256": workflow.checksum, "definition_json": definition}:
                    raise ConflictError("不可变工作流版本已登记其他定义")
                self._insert_graph(conn, binding, workflow, spec, key, checksum, verification, pin)
                if authorization is not None:
                    from app.persistence.identity_directory import IdentityTransaction
                    if authorization.get("subject") != binding.created_by or authorization.get("scope") != binding.scope.model_dump(mode="json"):
                        raise ConflictError("执行委托与 Run 身份或作用域不匹配")
                    IdentityTransaction(self._db, conn).put("executions", binding.run_id, authorization, new=True)
        except StorageBackendError as exc:
            cause = exc.__cause__
            if isinstance(cause, pymysql.err.IntegrityError) and cause.args and cause.args[0] == 1062:
                prior = self._replay(binding.scope, binding.created_by, key, checksum)
                if prior is not None:
                    return prior
            raise
        committed = self.get(scope=binding.scope, run_id=binding.run_id)
        if committed is None:
            raise ArtifactIntegrityError("已提交的逻辑 Run 不可读")
        return Submission(committed, True)

    def _insert_graph(self, conn: Any, binding: RunDesignBinding, workflow: Workflow, spec: LaunchSpec,
                      key: str, checksum: str, verification: VerificationContext | None = None,
                      pin: RunInputPin | None = None) -> None:
        if verification is not None:
            if self._verification_tasks is None:
                raise ConfigurationError("统一 Run 未装配 Verification Task 存储")
            self._verification_tasks.lock_context(
                conn, scope=binding.scope, design_id=binding.design_id, context=verification
            )
        from app.persistence.project_retention import require_active

        require_active(self._db, conn, binding.scope)
        self._db.execute(conn, "INSERT INTO platform_unified_runs "
                         "(run_id,scope_key,scope_json,design_id,design_revision_id,snapshot_hash,binding_checksum,"
                         "workflow_id,workflow_version,workflow_sha256,runtime_profile,runtime_profile_version,"
                         "configuration_json,approved_toolchain_json,requested_resources_json,approved_resources_json,"
                         "actor,request_sha256,idempotency_key_sha256,state,created_at,"
                         "verification_task_id,verification_plan_version_id,verification_plan_version,"
                         "verification_plan_checksum) "
                         "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,"
                         "%s,%s,%s,%s)",
                         (binding.run_id, binding.scope.scope_key, binding.scope.model_dump_json(), binding.design_id,
                          binding.design_revision_id, binding.snapshot_hash, binding.binding_checksum,
                          workflow.workflow_id, workflow.version, workflow.checksum,
                          spec.runtime_profile, spec.runtime_profile_version,
                          _json({"overrides": spec.overrides.payload(), "top_module": spec.top_module}),
                          spec.approved_toolchain.model_dump_json(), spec.requested_resources.model_dump_json(),
                          spec.approved_resources.model_dump_json(), binding.created_by, checksum, key, RunState.QUEUED,
                          binding.created_at.astimezone(UTC).replace(tzinfo=None),
                          None if verification is None else verification.task_id,
                          None if verification is None else verification.plan_version_id,
                          None if verification is None else verification.plan_version,
                          None if verification is None else verification.plan_checksum))
        self._bindings.insert_in_transaction(conn, binding)
        # 冻结输入与 Run 同事务：要么一起提交，要么一起回滚，
        # 不允许出现「有 Run 说不清自己跑了什么输入」的行。
        if pin is not None:
            self._input_pins.insert_in_transaction(
                conn, scope=binding.scope, run_id=binding.run_id, pin=pin,
                actor=binding.created_by, now=binding.created_at,
            )
        destinations = {edge.downstream_id for edge in workflow.edges}
        specs = {stage.stage_id: stage for stage in workflow.stages}
        with conn.cursor() as cursor:
            cursor.executemany("INSERT INTO platform_unified_stages (run_id,stage_id,position,stage_kind,state) "
                               "VALUES (%s,%s,%s,%s,%s)", [
                                   (binding.run_id, stage, position, specs[stage].kind,
                                    StageState.WAITING if stage in destinations else StageState.READY)
                                   for position, stage in enumerate(workflow.stage_order())
                               ])
            if workflow.edges:
                cursor.executemany(
                    "INSERT INTO platform_unified_stage_edges "
                    "(run_id,upstream_id,downstream_id,output_name,input_name,required) VALUES (%s,%s,%s,%s,%s,%s)",
                    [(binding.run_id, e.upstream_id, e.downstream_id, e.output_name, e.input_name, e.required)
                     for e in workflow.edges],
                )
        for stage in workflow.stage_order():
            if stage not in destinations:
                persist_pending(self._db, conn, intent_for(binding.scope, binding.run_id, stage))


def _idempotency_digest(key: str, *, regression: bool) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
        raise InvalidRequestError("无效的 Run 幂等键")
    # HTTP 幂等键字符集不含 NUL，不能占用回归派发保留命名空间。
    return sha256_of((("regression\0" if regression else "") + key).encode("ascii"))


class RunService:
    """只接收后端审批后的固定工作流，不接收草稿或内联 RTL。"""

    def __init__(self, designs: RevisionLedgerService, store: LogicalRunStore) -> None:
        self._designs = designs
        self._store = store

    def submit(self, *, scope: ResourceScope, actor: str, design_id: str, design_revision_id: str,
               workflow: Workflow, spec: LaunchSpec, idempotency_key: str,
               check_snapshot: Callable[[RevisionSnapshot], None] | None = None,
               regression: bool = False, verification: VerificationContext | None = None,
               plan_pin: PlanInputPin | None = None, accept_clamp: bool = False,
               pin_reason: str | None = None, authorization: dict[str, Any] | None = None) -> Submission:
        if not scope.executable or SUBJECT_PATTERN.fullmatch(actor) is None:
            raise InvalidRequestError("Run 必须由明确主体在工作区提交")
        if pin_reason is not None and pin_reason not in UNBOUND_REASONS:
            # 缺项码是代码里登记的枚举，不能由请求拼出来，否则入口可以自证野入口为合法。
            raise ConfigurationError("未登记的固定输入缺项码", reason=pin_reason)
        if verification is None:
            # 没有 Task/Plan 的入口（旧 Job 兼容口、回归派发）也必须留下 pin 行，
            # 但只能写已登记的缺项码，不得伪造一个默认 Plan。
            plan_pin = None
            reason = pin_reason or (
                "regression_dispatch" if regression else "no_verification_context"
            )
        else:
            if plan_pin is None:
                raise ConflictError("绑定的 Verification Plan 尚未登记完整输入，不能提交 Run")
            reason = pin_reason
        key = _idempotency_digest(idempotency_key, regression=regression)
        snapshot = self._designs.read_revision(scope=scope, revision_id=design_revision_id)
        revision = snapshot.revision
        if revision.design_id != design_id:
            raise ResourceNotFoundError("该设计不存在指定的已提交 Revision")
        if spec.top_module not in (None, revision.top_module):
            raise InvalidRequestError("Top 必须与已提交 Revision 一致；变更需先提交新 Revision")
        if check_snapshot is not None:
            check_snapshot(snapshot)
        request_payload: dict[str, object] = {
            "design_id": design_id, "revision_id": design_revision_id, "snapshot_hash": revision.snapshot_hash,
            "workflow_sha256": workflow.checksum,
            "spec": {**spec.model_dump(mode="json"), "overrides": spec.overrides.payload()},
        }
        if verification is not None:
            request_payload["verification"] = verification.model_dump(mode="json")
        checksum = text_bundle_digest(request_payload)
        binding = build_binding(run_id=uuid4().hex, snapshot=snapshot, overrides=spec.binding_overrides(),
                                created_by=actor, created_at=datetime.now(UTC))
        pin = pin_managed_run(
            design_id=design_id, revision_id=design_revision_id,
            snapshot_hash=revision.snapshot_hash, binding_checksum=binding.binding_checksum,
            workflow=workflow, spec=spec, accept_clamp=accept_clamp,
            verification=verification, plan_pin=plan_pin, reason=reason,
        )
        return self._store.insert(
            binding=binding, workflow=workflow, spec=spec, key=key, checksum=checksum,
            verification=verification, pin=pin, authorization=authorization,
        )
