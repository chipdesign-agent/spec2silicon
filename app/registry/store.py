"""注册表持久化（D 批）。

约束：

* entry 元数据可更新（状态、当前 revision、显示名），revision 只追加；
* 健康记录按 ``(tenant_id, entry_id, revision)`` upsert，带 TTL；
* 运行绑定 ``(scope_key, run_id, stage)`` 唯一：同一阶段的绑定不会因目录刷新
  静默改变，冲突时返回 409；失效只写 ``invalidated_at``，历史保留；
* 本模块只存元数据与 JSON 快照，不存源码、日志或凭据明文。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta

from app.errors import (
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.persistence.platform_db import PlatformDatabase
from app.registry.models import (
    HEALTH_TTL_MAX_S,
    HEALTH_TTL_S,
    Ecosystem,
    EntryKind,
    EntryStatus,
    HealthRecord,
    HealthState,
    ParamSpec,
    RegistryCandidate,
    RegistryEntry,
    RegistryRevision,
    SHA256_PATTERN,
    SourceKind,
    Stage,
    ToolBinding,
    ToolCapability,
    Transport,
    aware,
    utcnow,
)
from app.security.scope import ResourceLevel, ResourceScope

#: 单次列表返回上限：目录不是分页大表，超过这个量说明登记失控。
LIST_LIMIT_MAX = 200


class RegistryStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    # ------------------------------------------------------------------ 登记

    def create(
        self, *, entry: RegistryEntry, revision: RegistryRevision
    ) -> RegistryCandidate:
        """首次登记：entry 与 revision 1 必须在同一事务内落库。"""

        if revision.revision != 1 or entry.current_revision != 1:
            raise InvalidRequestError("首次登记必须从 revision 1 开始")
        with self._db.transaction() as conn:
            existing = self._db.fetch_one(
                conn,
                "SELECT entry_id FROM platform_registry_entries "
                " WHERE tenant_id = %s AND entry_id = %s",
                (entry.tenant, entry.entry_id),
            )
            if existing is not None:
                raise ConflictError("注册表条目已存在", entry_id=entry.entry_id)
            self._db.execute(
                conn,
                "INSERT INTO platform_registry_entries "
                "(entry_id, tenant_id, project_id, scope_key, kind, source_kind, "
                " ecosystem, transport, display_name, description, priority, status, "
                " current_revision, created_by, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    entry.entry_id,
                    entry.tenant,
                    entry.project,
                    entry.scope.scope_key,
                    entry.kind.value,
                    entry.source_kind.value,
                    entry.ecosystem.value,
                    entry.transport.value,
                    entry.display_name,
                    entry.description,
                    entry.priority,
                    entry.status.value,
                    entry.current_revision,
                    entry.created_by,
                    _naive(entry.created_at),
                    _naive(entry.updated_at),
                ),
            )
            self._insert_revision(conn, entry.tenant, entry.entry_id, revision)
        candidate = self.get(tenant=entry.tenant, entry_id=entry.entry_id)
        if candidate is None:  # pragma: no cover - 刚插入
            raise StorageBackendError("注册表条目写入后不可见", entry_id=entry.entry_id)
        return candidate

    def add_revision(
        self,
        *,
        tenant: str,
        entry_id: str,
        revision: RegistryRevision,
        now: datetime | None = None,
    ) -> RegistryCandidate:
        """追加 revision：号码必须严格 +1，旧 revision 与旧绑定保留。"""

        moment = now or utcnow()
        with self._db.transaction() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT current_revision, status FROM platform_registry_entries "
                " WHERE tenant_id = %s AND entry_id = %s FOR UPDATE",
                (tenant, entry_id),
            )
            if row is None:
                raise ResourceNotFoundError("注册表条目不存在", entry_id=entry_id)
            status = EntryStatus(str(row["status"]))
            if status is EntryStatus.TOMBSTONED:
                raise ConflictError("条目已墓碑，不能追加 revision", entry_id=entry_id)
            current = int(str(row["current_revision"]))
            if revision.revision != current + 1:
                raise ConflictError(
                    "revision 必须严格递增",
                    entry_id=entry_id,
                    expected=current + 1,
                    actual=revision.revision,
                )
            self._insert_revision(conn, tenant, entry_id, revision)
            self._db.execute(
                conn,
                "UPDATE platform_registry_entries SET current_revision=%s, updated_at=%s "
                " WHERE tenant_id=%s AND entry_id=%s",
                (revision.revision, _naive(moment), tenant, entry_id),
            )
            self._invalidate_for_entry(
                conn,
                tenant,
                entry_id,
                reason="tool_revision_changed",
                now=moment,
                max_revision=current,
            )
        candidate = self.get(tenant=tenant, entry_id=entry_id)
        if candidate is None:  # pragma: no cover
            raise StorageBackendError("注册表条目更新后不可见", entry_id=entry_id)
        return candidate

    def set_status(
        self,
        *,
        tenant: str,
        entry_id: str,
        status: EntryStatus,
        now: datetime | None = None,
    ) -> RegistryCandidate:
        """启停/墓碑：墓碑是终态，历史 binding 永远不会被删除。"""

        moment = now or utcnow()
        with self._db.transaction() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT status FROM platform_registry_entries "
                " WHERE tenant_id = %s AND entry_id = %s FOR UPDATE",
                (tenant, entry_id),
            )
            if row is None:
                raise ResourceNotFoundError("注册表条目不存在", entry_id=entry_id)
            current = EntryStatus(str(row["status"]))
            if current is EntryStatus.TOMBSTONED and status is not EntryStatus.TOMBSTONED:
                raise ConflictError("墓碑是不可恢复状态", entry_id=entry_id)
            if current is status:
                candidate = self.get(tenant=tenant, entry_id=entry_id)
                if candidate is None:  # pragma: no cover
                    raise ResourceNotFoundError("注册表条目不存在", entry_id=entry_id)
                return candidate
            self._db.execute(
                conn,
                "UPDATE platform_registry_entries SET status=%s, updated_at=%s "
                " WHERE tenant_id=%s AND entry_id=%s",
                (status.value, _naive(moment), tenant, entry_id),
            )
            if status is not EntryStatus.ENABLED:
                reason = (
                    "tool_tombstoned"
                    if status is EntryStatus.TOMBSTONED
                    else "tool_disabled"
                )
                self._invalidate_for_entry(
                    conn, tenant, entry_id, reason=reason, now=moment
                )
        candidate = self.get(tenant=tenant, entry_id=entry_id)
        if candidate is None:  # pragma: no cover
            raise StorageBackendError("注册表条目更新后不可见", entry_id=entry_id)
        return candidate

    # ------------------------------------------------------------------ 查询

    def get(
        self,
        *,
        tenant: str,
        entry_id: str,
        scope: ResourceScope | None = None,
        revision: int | None = None,
    ) -> RegistryCandidate | None:
        """按租户取条目；给了 ``scope`` 时按可见性返回 ``None``（对外 404）。"""

        entry = self._load_entry(tenant, entry_id)
        if entry is None:
            return None
        if scope is not None and not entry.visible_in(scope):
            return None
        number = entry.current_revision if revision is None else revision
        loaded = self._load_revision(tenant, entry_id, number)
        if loaded is None:
            if revision is None:  # pragma: no cover - 事务保证存在
                raise StorageBackendError("当前 revision 缺失", entry_id=entry_id)
            raise ResourceNotFoundError(
                "revision 不存在", entry_id=entry_id, revision=revision
            )
        return RegistryCandidate(
            entry=entry,
            revision=loaded,
            health=self.health(tenant=tenant, entry_id=entry_id, revision=number),
        )

    def list(
        self,
        *,
        scope: ResourceScope,
        kind: str | None = None,
        stage: Stage | None = None,
        include_disabled: bool = True,
        limit: int = LIST_LIMIT_MAX,
    ) -> tuple[RegistryCandidate, ...]:
        """返回该作用域可见的条目；墓碑默认不出现。"""

        if not 1 <= limit <= LIST_LIMIT_MAX:
            raise InvalidRequestError("limit 必须在 1..200", limit=limit)
        sql = (
            "SELECT * FROM platform_registry_entries "
            " WHERE tenant_id = %s AND status <> %s"
        )
        params: list[object] = [scope.tenant, EntryStatus.TOMBSTONED.value]
        if scope.level is ResourceLevel.TENANT:
            sql += " AND project_id IS NULL"
        else:
            sql += " AND (project_id IS NULL OR project_id = %s)"
            params.append(scope.project or "")
        if not include_disabled:
            sql += " AND status = %s"
            params.append(EntryStatus.ENABLED.value)
        if kind is not None:
            sql += " AND kind = %s"
            params.append(kind)
        sql += " ORDER BY priority DESC, entry_id ASC LIMIT %s"
        params.append(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, params)
        candidates: list[RegistryCandidate] = []
        for row in rows:
            candidate = self._candidate_from_row(row)
            if stage is not None and candidate.revision.capability(stage) is None:
                continue
            candidates.append(candidate)
        return tuple(candidates)

    # ------------------------------------------------------------------ 健康

    def record_health(
        self,
        *,
        tenant: str,
        entry_id: str,
        revision: int,
        state: HealthState,
        detail: str = "",
        source: str = "external_probe",
        ttl_s: int = HEALTH_TTL_S,
        now: datetime | None = None,
    ) -> HealthRecord:
        """记录外部探测结果；平台不在这里执行任何探测。"""

        if not 1 <= ttl_s <= HEALTH_TTL_MAX_S:
            raise InvalidRequestError(
                "健康缓存 TTL 越界", limit=HEALTH_TTL_MAX_S, value=ttl_s
            )
        moment = now or utcnow()
        record = HealthRecord(
            entry_id=entry_id,
            revision=revision,
            state=state,
            detail=detail,
            source=source,
            checked_at=moment,
            expires_at=moment + timedelta(seconds=ttl_s),
        )
        with self._db.transaction() as conn:
            exists = self._db.fetch_one(
                conn,
                "SELECT revision FROM platform_registry_revisions "
                " WHERE tenant_id = %s AND entry_id = %s AND revision = %s",
                (tenant, entry_id, revision),
            )
            if exists is None:
                raise ResourceNotFoundError(
                    "revision 不存在", entry_id=entry_id, revision=revision
                )
            self._db.execute(
                conn,
                "INSERT INTO platform_registry_health "
                "(tenant_id, entry_id, revision, state, detail, source, checked_at, "
                " expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                " ON DUPLICATE KEY UPDATE state=VALUES(state), detail=VALUES(detail), "
                " source=VALUES(source), checked_at=VALUES(checked_at), "
                " expires_at=VALUES(expires_at)",
                (
                    tenant,
                    entry_id,
                    revision,
                    record.state.value,
                    record.detail,
                    record.source,
                    _naive(record.checked_at),
                    _naive(record.expires_at),
                ),
            )
        return record

    def health(
        self, *, tenant: str, entry_id: str, revision: int, now: datetime | None = None
    ) -> HealthRecord:
        """读取健康；缺失或过期一律回落 ``UNKNOWN``（不缓存推断）。"""

        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_registry_health "
                " WHERE tenant_id = %s AND entry_id = %s AND revision = %s",
                (tenant, entry_id, revision),
            )
        moment = now or utcnow()
        if row is None:
            return HealthRecord.unknown(entry_id, revision, now=moment)
        record = HealthRecord(
            entry_id=entry_id,
            revision=revision,
            state=HealthState(str(row["state"])),
            detail=str(row["detail"]),
            source=str(row["source"]),
            checked_at=aware(row["checked_at"]) or moment,
            expires_at=aware(row["expires_at"]) or moment,
        )
        if record.expired(moment):
            return HealthRecord.unknown(entry_id, revision, now=moment)
        return record

    # ------------------------------------------------------------------ 绑定

    def bind(self, binding: ToolBinding) -> ToolBinding:
        """写入运行绑定；同 stage 已有不同绑定时 409，相同则幂等返回。"""

        with self._db.transaction() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_tool_bindings "
                " WHERE scope_key = %s AND run_id = %s AND stage = %s",
                (binding.scope.scope_key, binding.run_id, binding.stage.value),
            )
            if row is not None:
                current = _binding(row)
                if (
                    current.entry_id == binding.entry_id
                    and current.revision == binding.revision
                    and current.fallback == binding.fallback
                ):
                    return current
                raise ConflictError(
                    "该阶段已有工具绑定，不因目录刷新静默改变",
                    run_id=binding.run_id,
                    stage=binding.stage.value,
                )
            self._db.execute(
                conn,
                "INSERT INTO platform_tool_bindings "
                "(binding_id, tenant_id, project_id, workspace_id, scope_key, "
                " owner_subject, run_id, stage, requested_entry_id, requested_revision, "
                " entry_id, revision, fallback, fallback_reason, params_json, "
                " evidence_checksum, created_by, created_at, invalidated_at, "
                " invalid_reason) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "        %s, %s, %s, NULL, '')",
                (
                    binding.binding_id,
                    binding.scope.tenant,
                    binding.scope.project,
                    binding.scope.workspace,
                    binding.scope.scope_key,
                    binding.scope.owner,
                    binding.run_id,
                    binding.stage.value,
                    binding.requested_entry_id,
                    binding.requested_revision,
                    binding.entry_id,
                    binding.revision,
                    int(binding.fallback),
                    binding.fallback_reason,
                    json.dumps(binding.params, ensure_ascii=False, separators=(",", ":")),
                    binding.evidence_checksum,
                    binding.created_by,
                    _naive(binding.created_at),
                ),
            )
        return binding

    def binding(
        self, *, scope: ResourceScope, run_id: str, stage: Stage
    ) -> ToolBinding | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_tool_bindings "
                " WHERE scope_key = %s AND run_id = %s AND stage = %s",
                (scope.scope_key, run_id, stage.value),
            )
        return None if row is None else _binding(row)

    def run_bindings(self, *, scope: ResourceScope, run_id: str) -> tuple[ToolBinding, ...]:
        """含已失效历史；调用方必须按 ``invalidated_at`` 决定证据能否复用。"""

        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_tool_bindings "
                " WHERE scope_key = %s AND run_id = %s ORDER BY created_at, stage",
                (scope.scope_key, run_id),
            )
        return tuple(_binding(row) for row in rows)

    def attach_evidence(
        self,
        *,
        scope: ResourceScope,
        binding_id: str,
        checksum: str,
    ) -> ToolBinding:
        """把原生报告 checksum 绑到仍有效的 binding；失效绑定不再接受新证据。"""

        if not SHA256_PATTERN.match(checksum or ""):
            raise InvalidRequestError("evidence checksum 非法", checksum=checksum)
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_tool_bindings SET evidence_checksum=%s "
                " WHERE binding_id=%s AND scope_key=%s AND invalidated_at IS NULL",
                (checksum, binding_id, scope.scope_key),
            )
            if changed != 1:
                raise ConflictError(
                    "绑定不存在、已失效或已登记证据", binding_id=binding_id
                )
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_tool_bindings "
                " WHERE binding_id=%s AND scope_key=%s",
                (binding_id, scope.scope_key),
            )
        if row is None:  # pragma: no cover - 刚更新
            raise ResourceNotFoundError("绑定不存在", binding_id=binding_id)
        return _binding(row)

    def invalidate_run_bindings(
        self,
        *,
        scope: ResourceScope,
        run_id: str,
        reason: str,
        now: datetime | None = None,
    ) -> int:
        """按依赖失效：只标记，不删除；旧结论保留但不得继续复用。"""

        if not (reason or "").strip():
            raise InvalidRequestError("失效必须给出原因")
        with self._db.transaction() as conn:
            return self._db.execute(
                conn,
                "UPDATE platform_tool_bindings SET invalidated_at=%s, invalid_reason=%s "
                " WHERE scope_key=%s AND run_id=%s AND invalidated_at IS NULL",
                (_naive(now or utcnow()), reason[:200], scope.scope_key, run_id),
            )

    # ------------------------------------------------------------------ 内部

    def _insert_revision(
        self, conn, tenant: str, entry_id: str, revision: RegistryRevision
    ) -> None:
        self._db.execute(
            conn,
            "INSERT INTO platform_registry_revisions "
            "(tenant_id, entry_id, revision, adapter, parser, schema_digest, "
            " command_name, image_digest, endpoint_ref, secret_ref, capabilities_json, "
            " params_json, note, created_by, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                tenant,
                entry_id,
                revision.revision,
                revision.adapter,
                revision.parser,
                revision.schema_digest,
                revision.command_name,
                revision.image_digest,
                revision.endpoint_ref,
                revision.secret_ref,
                _json_list(revision.capabilities),
                _json_list(revision.params),
                revision.note,
                revision.created_by,
                _naive(revision.created_at),
            ),
        )

    def _invalidate_for_entry(
        self,
        conn,
        tenant: str,
        entry_id: str,
        *,
        reason: str,
        now: datetime,
        max_revision: int | None = None,
    ) -> None:
        sql = (
            "UPDATE platform_tool_bindings SET invalidated_at=%s, invalid_reason=%s "
            " WHERE tenant_id=%s AND entry_id=%s AND invalidated_at IS NULL"
        )
        params: list[object] = [_naive(now), reason, tenant, entry_id]
        if max_revision is not None:
            sql += " AND revision <= %s"
            params.append(max_revision)
        self._db.execute(conn, sql, params)

    def _candidate_from_row(self, row: dict[str, object]) -> RegistryCandidate:
        """用已取出的 entry 行装配候选，避免重复查询 entry 本身。"""

        entry = _entry(row)
        loaded = self._load_revision(entry.tenant, entry.entry_id, entry.current_revision)
        if loaded is None:  # pragma: no cover - 事务保证存在
            raise StorageBackendError("当前 revision 缺失", entry_id=entry.entry_id)
        return RegistryCandidate(
            entry=entry,
            revision=loaded,
            health=self.health(
                tenant=entry.tenant,
                entry_id=entry.entry_id,
                revision=entry.current_revision,
            ),
        )

    def _load_entry(self, tenant: str, entry_id: str) -> RegistryEntry | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_registry_entries "
                " WHERE tenant_id = %s AND entry_id = %s",
                (tenant, entry_id),
            )
        return None if row is None else _entry(row)

    def _load_revision(
        self, tenant: str, entry_id: str, revision: int
    ) -> RegistryRevision | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_registry_revisions "
                " WHERE tenant_id = %s AND entry_id = %s AND revision = %s",
                (tenant, entry_id, revision),
            )
        return None if row is None else _revision(row)


# --------------------------------------------------------------------------- 行转换


def _naive(value: datetime) -> datetime:
    return value.replace(tzinfo=None)


def _json_list(items: Sequence[ToolCapability | ParamSpec]) -> str:
    payload = [item.model_dump(mode="json") for item in items]
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _entry(row: dict[str, object]) -> RegistryEntry:
    tenant = str(row["tenant_id"])
    project = None if row["project_id"] is None else str(row["project_id"])
    scope = (
        ResourceScope.tenant_scope(tenant)
        if project is None
        else ResourceScope.project_scope(tenant, project)
    )
    return RegistryEntry(
        entry_id=str(row["entry_id"]),
        kind=EntryKind(str(row["kind"])),
        source_kind=SourceKind(str(row["source_kind"])),
        ecosystem=Ecosystem(str(row["ecosystem"])),
        transport=Transport(str(row["transport"])),
        scope=scope,
        display_name=str(row["display_name"]),
        description=str(row["description"]),
        priority=int(str(row["priority"])),
        status=EntryStatus(str(row["status"])),
        current_revision=int(str(row["current_revision"])),
        created_by=str(row["created_by"]),
        created_at=aware(row["created_at"]) or utcnow(),
        updated_at=aware(row["updated_at"]) or utcnow(),
    )


def _revision(row: dict[str, object]) -> RegistryRevision:
    return RegistryRevision(
        revision=int(str(row["revision"])),
        adapter=str(row["adapter"]),
        parser=str(row["parser"]),
        schema_digest=None if row["schema_digest"] is None else str(row["schema_digest"]),
        command_name=None if row["command_name"] is None else str(row["command_name"]),
        image_digest=None if row["image_digest"] is None else str(row["image_digest"]),
        endpoint_ref=None if row["endpoint_ref"] is None else str(row["endpoint_ref"]),
        secret_ref=None if row["secret_ref"] is None else str(row["secret_ref"]),
        capabilities=tuple(json.loads(str(row["capabilities_json"]))),
        params=tuple(json.loads(str(row["params_json"]))),
        note=str(row["note"]),
        created_by=str(row["created_by"]),
        created_at=aware(row["created_at"]) or utcnow(),
    )


def _binding(row: dict[str, object]) -> ToolBinding:
    owner = row["owner_subject"]
    workspace = row["workspace_id"]
    if not owner or not workspace:  # pragma: no cover - DDL 已约束非空
        raise StorageBackendError("绑定缺少工作区归属", binding_id=str(row["binding_id"]))
    return ToolBinding(
        binding_id=str(row["binding_id"]),
        scope=ResourceScope.workspace_scope(
            str(row["tenant_id"]),
            str(row["project_id"]),
            str(workspace),
            str(owner),
        ),
        run_id=str(row["run_id"]),
        stage=Stage(str(row["stage"])),
        requested_entry_id=(
            None if row["requested_entry_id"] is None else str(row["requested_entry_id"])
        ),
        requested_revision=(
            None if row["requested_revision"] is None else int(str(row["requested_revision"]))
        ),
        entry_id=str(row["entry_id"]),
        revision=int(str(row["revision"])),
        fallback=bool(row["fallback"]),
        fallback_reason=str(row["fallback_reason"]),
        params=dict(json.loads(str(row["params_json"]))),
        evidence_checksum=(
            None if row["evidence_checksum"] is None else str(row["evidence_checksum"])
        ),
        created_by=str(row["created_by"]),
        created_at=aware(row["created_at"]) or utcnow(),
        invalidated_at=aware(row["invalidated_at"]),
        invalid_reason=str(row["invalid_reason"]),
    )


__all__ = ["LIST_LIMIT_MAX", "RegistryStore"]
