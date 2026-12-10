"""远程 EDA Provider 的 MySQL 存储（unified_15 的两张 provider 表）。

约定与 :class:`~app.verification.profile_store.SimulatorProfileStore` 一致：
版本行只追加、读路径校 checksum、跨作用域与不存在都给同一个 404。

不得越过的边界：

* **版本号推进串行化在 registry 条目行锁上**：``provider_id`` 外键指向
  ``platform_registry_entries``，``SELECT ... FOR UPDATE`` 该行即可保证同一 provider
  的 ``(tenant_id, provider_id, version)`` 不会被并发写撞号，不必再建 head 表；
* 探测行的终态不可回退：``finish_probe`` 只更新 ``state='running'`` 的行，
  同一结论可幂等重放，不同结论一律冲突（方案 §7.2「迟到结果」）；
* 超过 :data:`~app.verification.provider_models.PROBE_DEADLINE_S` 仍是 running 的行
  由 :meth:`EdaProviderStore.reap_stale_probes` 判为 ``lost`` —— 进程崩在半路
  不能永远把"未知"显示成"进行中"；
* 本模块只做 SQL：不解析工具输出、不发网络请求、不读凭据。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pymysql

from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    PreconditionFailedError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.verification.provider_models import (
    PROBE_DEADLINE_S,
    ProbeFailure,
    ProbeFindings,
    ProbeState,
    ProviderProbeRecord,
    ProviderStatus,
    ProviderVersionRecord,
    RemoteProviderSpec,
    capability_digest_for,
    probe_result_digest,
    probe_running_placeholder,
    provider_row_digest,
)

_VERSION_COLUMNS = (
    "provider_version_id,tenant_id,provider_id,scope_key,version,vendor,protocol,"
    "adapter_version,endpoint,secret_ref,capabilities_json,timeouts_json,status,checksum,"
    "created_by,created_at"
)
_PROBE_COLUMNS = (
    "probe_id,scope_key,tenant_id,provider_id,provider_version_id,state,remote_job_id,"
    "result_json,result_checksum,capability_digest,started_at,finished_at,created_by"
)
_RUNNING_PLACEHOLDER = json.dumps(
    probe_running_placeholder(), ensure_ascii=False, sort_keys=True, separators=(",", ":"),
)


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


def _aware(value: datetime | None) -> datetime:
    if value is None:
        raise ArtifactIntegrityError("EDA Provider 行时间字段缺失")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _json_object(raw: object, *, label: str) -> dict[str, Any]:
    try:
        value = json.loads(str(raw))
    except ValueError as exc:
        raise ArtifactIntegrityError(f"{label} 不是合法 JSON") from exc
    if not isinstance(value, dict):
        raise ArtifactIntegrityError(f"{label} 结构非法")
    return value


def _is_duplicate(exc: BaseException) -> bool:
    """唯一键冲突；``PlatformDatabase.execute()`` 已把原始错误包进 ``__cause__``。"""

    current: BaseException | None = exc
    while current is not None:
        if (isinstance(current, pymysql.err.IntegrityError) and current.args
                and int(current.args[0]) == 1062):
            return True
        current = current.__cause__
    return False


def _version(row: dict[str, Any], scope: ResourceScope) -> ProviderVersionRecord:
    status_value = str(row["status"])
    if status_value not in tuple(item.value for item in ProviderStatus):
        raise ArtifactIntegrityError("EDA Provider 状态不在允许列表")
    spec = RemoteProviderSpec.model_validate(_spec_payload(row))
    capabilities = _json_object(row["capabilities_json"], label="provider 能力快照")
    record = ProviderVersionRecord(
        provider_version_id=str(row["provider_version_id"]),
        tenant_id=str(row["tenant_id"]),
        provider_id=str(row["provider_id"]),
        scope=scope,
        version=int(row["version"]),
        spec=spec,
        status=ProviderStatus(status_value),
        capabilities=capabilities,
        checksum=str(row["checksum"]),
        created_by=str(row["created_by"]),
        created_at=_aware(row["created_at"]),
    )
    if record.digest != record.checksum:
        raise ArtifactIntegrityError("provider 版本行内容与登记的 checksum 不一致")
    return record


def _spec_payload(row: dict[str, Any]) -> dict[str, Any]:
    """从列值重建 spec 正文；配置字段散落多列，重建后必须与 checksum 对得上。"""

    timeouts = _json_object(row["timeouts_json"], label="provider 超时")
    vendor, protocol = str(row["vendor"]), str(row["protocol"])
    if protocol not in {"mcp", "http", "rpc"}:
        raise ArtifactIntegrityError("provider 协议不在允许列表")
    secret_ref = row["secret_ref"]
    return {
        "schema": 1,
        "vendor": vendor,
        "protocol": protocol,
        "adapter_version": str(row["adapter_version"]),
        "endpoint_id": str(row["capabilities_json"] and _endpoint_id(row)),
        "endpoint": str(row["endpoint"]),
        "secret_ref": None if secret_ref is None else str(secret_ref),
        "timeouts": timeouts,
        "notes": _notes(row),
    }


def _endpoint_id(row: dict[str, Any]) -> str:
    capabilities = _json_object(row["capabilities_json"], label="provider 能力快照")
    value = capabilities.get("endpoint_id")
    if not isinstance(value, str) or not value:
        raise ArtifactIntegrityError("provider 行缺少端点审批身份")
    return value


def _notes(row: dict[str, Any]) -> str:
    capabilities = _json_object(row["capabilities_json"], label="provider 能力快照")
    return str(capabilities.get("notes") or "")


def _probe(row: dict[str, Any], scope: ResourceScope) -> ProviderProbeRecord:
    state_value = str(row["state"])
    if state_value not in tuple(item.value for item in ProbeState):
        raise ArtifactIntegrityError("provider 探测状态不在允许列表")
    state = ProbeState(state_value)
    raw = _json_object(row["result_json"], label="provider 探测结论")
    checksum = str(row["result_checksum"])
    if checksum != text_bundle_digest(raw):
        raise ArtifactIntegrityError("provider 探测结论与 result_checksum 不一致")
    findings: ProbeFindings | None = None
    if state is ProbeState.RUNNING:
        if raw != probe_running_placeholder():
            raise ArtifactIntegrityError("进行中的探测行不应带有结论正文")
        if row["finished_at"] is not None:
            raise ArtifactIntegrityError("进行中的探测行不应有结束时间")
    else:
        if raw == probe_running_placeholder():
            raise ArtifactIntegrityError("终态探测行仍是占位正文")
        findings = ProbeFindings.model_validate(raw)
        if str(row["capability_digest"] or "") != capability_digest_for(findings):
            raise ArtifactIntegrityError("provider 能力摘要与探测结论不一致")
        if _probe_state_for(findings) is not state:
            raise ArtifactIntegrityError("provider 探测终态与结论不符")
    remote_job = row["remote_job_id"]
    return ProviderProbeRecord(
        probe_id=str(row["probe_id"]),
        scope=scope,
        tenant_id=str(row["tenant_id"]),
        provider_id=str(row["provider_id"]),
        provider_version_id=str(row["provider_version_id"]),
        state=state,
        findings=findings,
        result_checksum=checksum,
        capability_digest=None if row["capability_digest"] is None else str(row["capability_digest"]),
        remote_job_id=None if remote_job is None else str(remote_job),
        started_at=_aware(row["started_at"]),
        finished_at=None if row["finished_at"] is None else _aware(row["finished_at"]),
        created_by=str(row["created_by"]),
    )


def _probe_state_for(findings: ProbeFindings) -> ProbeState:
    """结论决定终态：能批准能力才算 passed，否则只是"探完了但不可用"。"""

    return ProbeState.PASSED if findings.grants_capabilities else ProbeState.FAILED


class EdaProviderStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_unified_schema()

    # ---------------------------------------------------------------- 读取

    def get_version(
        self, *, scope: ResourceScope, tenant_id: str, provider_id: str, version: int,
    ) -> ProviderVersionRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_VERSION_COLUMNS} FROM platform_eda_provider_versions "
                "WHERE tenant_id=%s AND provider_id=%s AND version=%s AND scope_key=%s",
                (tenant_id, provider_id, version, scope.scope_key),
            )
        return None if row is None else _version(row, scope)

    def find_version(
        self, *, scope: ResourceScope, provider_version_id: str
    ) -> ProviderVersionRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_VERSION_COLUMNS} FROM platform_eda_provider_versions "
                "WHERE provider_version_id=%s AND scope_key=%s",
                (provider_version_id, scope.scope_key),
            )
        return None if row is None else _version(row, scope)

    def require_version(
        self, *, scope: ResourceScope, provider_version_id: str
    ) -> ProviderVersionRecord:
        record = self.find_version(scope=scope, provider_version_id=provider_version_id)
        if record is None:
            raise ResourceNotFoundError("EDA Provider 版本不存在",
                                        provider_version_id=provider_version_id)
        return record

    def latest_version(
        self, *, scope: ResourceScope, tenant_id: str, provider_id: str
    ) -> ProviderVersionRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_VERSION_COLUMNS} FROM platform_eda_provider_versions "
                "WHERE tenant_id=%s AND provider_id=%s AND scope_key=%s "
                "ORDER BY version DESC LIMIT 1",
                (tenant_id, provider_id, scope.scope_key),
            )
        return None if row is None else _version(row, scope)

    def list_versions(
        self,
        *,
        scope: ResourceScope,
        tenant_id: str,
        provider_id: str | None = None,
        status: ProviderStatus | None = None,
        limit: int = 50,
        before_version: int | None = None,
    ) -> tuple[ProviderVersionRecord, ...]:
        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        sql = [
            f"SELECT {_VERSION_COLUMNS} FROM platform_eda_provider_versions",
            "WHERE tenant_id=%s AND scope_key=%s",
        ]
        params: list[object] = [tenant_id, scope.scope_key]
        if provider_id is not None:
            sql.append("AND provider_id=%s")
            params.append(provider_id)
        if status is not None:
            sql.append("AND status=%s")
            params.append(status.value)
        if before_version is not None:
            sql.append("AND version < %s")
            params.append(before_version)
        sql.append("ORDER BY version DESC, provider_id ASC LIMIT %s")
        params.append(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, " ".join(sql), tuple(params))
        return tuple(_version(row, scope) for row in rows)

    def get_probe(self, *, scope: ResourceScope, probe_id: str) -> ProviderProbeRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_PROBE_COLUMNS} FROM platform_eda_provider_probes "
                "WHERE probe_id=%s AND scope_key=%s",
                (probe_id, scope.scope_key),
            )
        return None if row is None else _probe(row, scope)

    def list_probes(
        self,
        *,
        scope: ResourceScope,
        provider_id: str,
        provider_version_id: str | None = None,
        limit: int = 20,
    ) -> tuple[ProviderProbeRecord, ...]:
        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        sql = [
            f"SELECT {_PROBE_COLUMNS} FROM platform_eda_provider_probes",
            "WHERE scope_key=%s AND provider_id=%s",
        ]
        params: list[object] = [scope.scope_key, provider_id]
        if provider_version_id is not None:
            sql.append("AND provider_version_id=%s")
            params.append(provider_version_id)
        sql.append("ORDER BY started_at DESC, probe_id DESC LIMIT %s")
        params.append(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, " ".join(sql), tuple(params))
        return tuple(_probe(row, scope) for row in rows)

    # ---------------------------------------------------------------- 写入

    def register_version(
        self,
        *,
        scope: ResourceScope,
        tenant_id: str,
        provider_id: str,
        spec: RemoteProviderSpec,
        actor: str,
        now: datetime,
    ) -> tuple[ProviderVersionRecord, bool]:
        """追加一个 provider 版本；配置与最新版本相同则幂等回放（不催生空版本）。"""

        placeholder = uuid4().hex
        capabilities: dict[str, Any] = {
            "schema": 1,
            "endpoint_id": spec.endpoint_id,
            "notes": spec.notes,
            "granted": [],
            "tools": [],
            "source_probe_id": None,
            "capability_digest": None,
            "approved_by": None,
            "license_state": None,
        }
        try:
            with self._db.transaction() as conn:
                current = self._lock_latest(conn, scope=scope, tenant_id=tenant_id,
                                            provider_id=provider_id)
                if current is not None and current.spec.checksum == spec.checksum:
                    if current.status is ProviderStatus.ARCHIVED:
                        raise ConflictError(
                            "该 provider 配置属于已归档版本，请改配置或另建 provider",
                            version=current.version,
                        )
                    return current, False
                version_no = 1 if current is None else current.version + 1
                stored = ProviderVersionRecord(
                    provider_version_id=placeholder,
                    tenant_id=tenant_id,
                    provider_id=provider_id,
                    scope=scope,
                    version=version_no,
                    spec=spec,
                    status=ProviderStatus.PENDING,
                    capabilities=capabilities,
                    checksum=provider_row_digest(
                        spec=spec, status=ProviderStatus.PENDING, capabilities=capabilities,
                    ),
                    created_by=actor,
                    created_at=now,
                )
                self._insert_version(conn, record=stored, provider_version_id=placeholder,
                                     now=now)
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                raise ConflictError(
                    "该 provider 版本号已被占用，请重试", provider_id=provider_id
                ) from exc
            if isinstance(exc, StorageBackendError):
                raise
            raise StorageBackendError("登记 EDA Provider 失败", error=str(exc)) from exc
        created = self.require_version(scope=scope, provider_version_id=placeholder)
        return created, True

    def _insert_version(
        self, conn: Any, *, record: ProviderVersionRecord, provider_version_id: str, now: datetime,
    ) -> None:
        self._db.execute(
            conn,
            "INSERT INTO platform_eda_provider_versions "
            "(provider_version_id,tenant_id,provider_id,scope_key,version,vendor,protocol,"
            "adapter_version,endpoint,secret_ref,capabilities_json,timeouts_json,status,checksum,"
            "created_by,created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (provider_version_id, record.tenant_id, record.provider_id, record.scope.scope_key,
             record.version, record.spec.vendor, record.spec.protocol,
             record.spec.adapter_version, record.spec.endpoint, record.spec.secret_ref,
             json.dumps(record.capabilities, ensure_ascii=False, sort_keys=True,
                        separators=(",", ":")),
             json.dumps(record.spec.timeouts.payload(), ensure_ascii=False, sort_keys=True,
                        separators=(",", ":")),
             record.status.value, record.checksum, record.created_by, _naive(now)),
        )

    def _lock_latest(
        self, conn: Any, *, scope: ResourceScope, tenant_id: str, provider_id: str,
    ) -> ProviderVersionRecord | None:
        """先锁 registry 条目行（串行化版本号），再读回最新版本。"""

        entry = self._db.fetch_one(
            conn,
            "SELECT entry_id FROM platform_registry_entries "
            "WHERE tenant_id=%s AND entry_id=%s FOR UPDATE",
            (tenant_id, provider_id),
        )
        if entry is None:
            raise ConflictError(
                "provider 必须先作为已批准的注册条目登记", provider_id=provider_id
            )
        row = self._db.fetch_one(
            conn,
            "SELECT provider_version_id FROM platform_eda_provider_versions "
            "WHERE tenant_id=%s AND provider_id=%s AND scope_key=%s "
            "ORDER BY version DESC LIMIT 1 FOR UPDATE",
            (tenant_id, provider_id, scope.scope_key),
        )
        if row is None:
            return None
        latest = self._db.fetch_one(
            conn,
            f"SELECT {_VERSION_COLUMNS} FROM platform_eda_provider_versions "
            "WHERE provider_version_id=%s",
            (row["provider_version_id"],),
        )
        return None if latest is None else _version(latest, scope)

    def set_status(
        self,
        *,
        scope: ResourceScope,
        provider_version_id: str,
        expected_status: ProviderStatus,
        status: ProviderStatus,
        now: datetime,
        actor: str = "",
        findings: ProbeFindings | None = None,
        probe: ProviderProbeRecord | None = None,
    ) -> ProviderVersionRecord:
        """状态迁移；带 ``findings`` 时同时批准能力（只接受通过的探测）。"""

        if findings is not None and (probe is None or not probe.terminal):
            raise InvalidRequestError("批准能力必须引用一条已终结的探测")
        if findings is not None and probe is not None:
            # 批准所用结论必须真就是那条探测行里存的东西：否则改内存对象就能
            # 凭空造出一份能力，读路径的 checksum 对账也就失去意义。
            if probe.provider_version_id != provider_version_id:
                raise InvalidRequestError("探测不属于该 provider 版本")
            if probe.findings is None or probe_result_digest(findings) != probe.result_checksum:
                raise ArtifactIntegrityError("批准结论与该探测行的落库正文不一致")
            if probe.capability_digest != capability_digest_for(findings):
                raise ArtifactIntegrityError("批准结论的能力摘要与探测行不一致")
        with self._db.transaction() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_VERSION_COLUMNS} FROM platform_eda_provider_versions "
                "WHERE provider_version_id=%s AND scope_key=%s FOR UPDATE",
                (provider_version_id, scope.scope_key),
            )
            if row is None:
                raise ResourceNotFoundError("EDA Provider 版本不存在",
                                            provider_version_id=provider_version_id)
            record = _version(row, scope)
            if record.status is not expected_status:
                raise PreconditionFailedError(
                    "provider 状态已被他人修改",
                    expected_status=expected_status.value,
                    actual_status=record.status.value,
                )
            capabilities = dict(record.capabilities)
            if findings is not None and probe is not None:
                capabilities = record.grant(findings=findings, probe_id=probe.probe_id,
                                           probe_checksum=probe.result_checksum, actor=actor)
                capabilities["endpoint_id"] = record.spec.endpoint_id
                capabilities["notes"] = record.spec.notes
            self._db.execute(
                conn,
                "UPDATE platform_eda_provider_versions SET status=%s,capabilities_json=%s,"
                "checksum=%s WHERE provider_version_id=%s AND scope_key=%s AND status=%s",
                (status.value,
                 json.dumps(capabilities, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                 provider_row_digest(spec=record.spec, status=status, capabilities=capabilities),
                 provider_version_id, scope.scope_key, expected_status.value),
            )
        updated = self.require_version(scope=scope, provider_version_id=provider_version_id)
        if updated.version != record.version or updated.spec.checksum != record.spec.checksum:
            raise ArtifactIntegrityError("provider 版本身份在状态迁移中发生变化")
        return updated

    def start_probe(
        self,
        *,
        scope: ResourceScope,
        tenant_id: str,
        provider_id: str,
        provider_version_id: str,
        actor: str,
        now: datetime,
    ) -> ProviderProbeRecord:
        """登记一条 running 探测；结论由 :meth:`finish_probe` 之后写入。"""

        probe_id = uuid4().hex
        try:
            with self._db.transaction() as conn:
                version = self._db.fetch_one(
                    conn,
                    "SELECT provider_version_id FROM platform_eda_provider_versions "
                    "WHERE provider_version_id=%s AND tenant_id=%s AND provider_id=%s "
                    "AND scope_key=%s",
                    (provider_version_id, tenant_id, provider_id, scope.scope_key),
                )
                if version is None:
                    raise ResourceNotFoundError("EDA Provider 版本不存在",
                                                provider_version_id=provider_version_id)
                self._db.execute(
                    conn,
                    "INSERT INTO platform_eda_provider_probes "
                    "(probe_id,scope_key,tenant_id,provider_id,provider_version_id,state,"
                    "remote_job_id,result_json,result_checksum,capability_digest,started_at,"
                    "finished_at,created_by) "
                    "VALUES (%s,%s,%s,%s,%s,%s,NULL,%s,%s,NULL,%s,NULL,%s)",
                    (probe_id, scope.scope_key, tenant_id, provider_id, provider_version_id,
                     ProbeState.RUNNING.value, _RUNNING_PLACEHOLDER,
                     text_bundle_digest(probe_running_placeholder()), _naive(now), actor),
                )
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                raise ConflictError("探测 ID 冲突", probe_id=probe_id) from exc
            if isinstance(exc, StorageBackendError):
                raise
            raise StorageBackendError("登记 provider 探测失败", error=str(exc)) from exc
        created = self.get_probe(scope=scope, probe_id=probe_id)
        if created is None:  # pragma: no cover - 同事务写入必然可见
            raise ArtifactIntegrityError("provider 探测行写入后不可见")
        return created

    def finish_probe(
        self,
        *,
        scope: ResourceScope,
        probe_id: str,
        findings: ProbeFindings | None = None,
        failure: ProbeFailure | None = None,
        remote_job_id: str | None = None,
        now: datetime | None = None,
    ) -> tuple[ProviderProbeRecord, bool]:
        """把 running 行终结；迟到或矛盾结论一律拒绝。"""

        moment = now or datetime.now(UTC)
        if (findings is None) == (failure is None):
            raise InvalidRequestError("必须且只能给出结论或失败归类")
        payload = (
            findings.capabilities() if findings is not None
            else ProbeFindings(
                reachable=False, protocol_ok=False, auth_ok=False,
                failure=failure, detail=_safe_detail(failure),
            ).capabilities()
        )
        digest = text_bundle_digest(payload)
        capability_digest = capability_digest_for(
            findings if findings is not None else ProbeFindings.model_validate(payload)
        )
        state = (
            _probe_state_for(findings) if findings is not None else ProbeState.FAILED
        )
        with self._db.transaction() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_PROBE_COLUMNS} FROM platform_eda_provider_probes "
                "WHERE probe_id=%s AND scope_key=%s FOR UPDATE",
                (probe_id, scope.scope_key),
            )
            if row is None:
                raise ResourceNotFoundError("provider 探测不存在", probe_id=probe_id)
            existing = _probe(row, scope)
            if existing.state is not ProbeState.RUNNING:
                if existing.result_checksum == digest:
                    return existing, False
                raise ConflictError(
                    "探测已进入终态，迟到或不同的结论不予覆写",
                    probe_id=probe_id, state=existing.state.value,
                )
            self._db.execute(
                conn,
                "UPDATE platform_eda_provider_probes SET state=%s,result_json=%s,"
                "result_checksum=%s,capability_digest=%s,remote_job_id=%s,finished_at=%s "
                "WHERE probe_id=%s AND scope_key=%s AND state=%s",
                (state.value,
                 json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                 digest, capability_digest, remote_job_id, _naive(moment),
                 probe_id, scope.scope_key, ProbeState.RUNNING.value),
            )
        finished = self.get_probe(scope=scope, probe_id=probe_id)
        if finished is None or not finished.terminal:  # pragma: no cover
            raise ArtifactIntegrityError("provider 探测终结后状态不可见")
        return finished, True

    def note_remote_job(
        self, *, scope: ResourceScope, probe_id: str, remote_job_id: str,
    ) -> ProviderProbeRecord:
        """回写远程作业 ID（用于崩溃后 reconcile）；不改变探测状态。"""

        if not remote_job_id or len(remote_job_id) > 191:
            raise InvalidRequestError("remote_job_id 长度必须在 1..191")
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_eda_provider_probes SET remote_job_id=%s "
                "WHERE probe_id=%s AND scope_key=%s AND remote_job_id IS NULL",
                (remote_job_id, probe_id, scope.scope_key),
            )
            if not changed:
                raise ConflictError("探测行已回写过远程作业 ID 或不存在", probe_id=probe_id)
        record = self.get_probe(scope=scope, probe_id=probe_id)
        if record is None:  # pragma: no cover
            raise ResourceNotFoundError("provider 探测不存在", probe_id=probe_id)
        return record

    def reap_stale_probes(
        self, *, scope: ResourceScope, now: datetime, deadline_s: int = PROBE_DEADLINE_S,
    ) -> int:
        """把超过期限仍 running 的探测判为 lost；返回处理条数。"""

        if deadline_s < 1:
            raise InvalidRequestError("deadline_s 必须为正")
        cutoff = _naive(now - timedelta(seconds=deadline_s))
        lost = ProbeFindings(
            reachable=True, protocol_ok=False, auth_ok=False,
            failure=ProbeFailure.LOST, detail="探测进程未在期限内给出结论，按未知处理",
        )
        payload = lost.capabilities()
        with self._db.transaction() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT probe_id FROM platform_eda_provider_probes "
                "WHERE scope_key=%s AND state=%s AND started_at <= %s",
                (scope.scope_key, ProbeState.RUNNING.value, cutoff),
            )
            for row in rows:
                self._db.execute(
                    conn,
                    "UPDATE platform_eda_provider_probes SET state=%s,result_json=%s,"
                    "result_checksum=%s,capability_digest=%s,finished_at=%s "
                    "WHERE probe_id=%s AND state=%s",
                    (ProbeState.FAILED.value,
                     json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                separators=(",", ":")),
                     text_bundle_digest(payload),
                     capability_digest_for(lost),
                     _naive(now), row["probe_id"], ProbeState.RUNNING.value),
                )
        return len(rows)


def _safe_detail(failure: ProbeFailure | None) -> str:
    """失败归类之外不带任何原文：外部输出可能含凭据，必须脱敏后才入库。"""

    return f"探测未通过：{failure.value if failure is not None else 'unknown'}"


__all__ = ["EdaProviderStore"]
