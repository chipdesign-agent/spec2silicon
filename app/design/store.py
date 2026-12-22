"""设计 / revision 的持久化（阶段十三 P0-B）。

三条不可让步的约束（对应总纲 §6 不变量 3/4/8）：

1. **revision 只 INSERT**：本模块没有任何针对 revision 表的 UPDATE 语句；
   不可变性由"没有写入路径"保证，而不是靠约定；
2. **提交是单事务**：``INSERT revision`` 与 ``UPDATE platform_designs head_*``
   同生共死，CAS 条件为 ``draft_version = :expected AND head_seq < :new_seq``，
   影响 0 行即整事务回滚并抛 :class:`ConflictError`；
3. **草稿写用乐观锁**：``UPDATE ... WHERE draft_version = :expected``，不提供
   "最后写入者赢"。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import pymysql

from app.design.models import (
    DESIGN_KEY_RE,
    CommitResult,
    DesignDraftBody,
    DesignFileRow,
    DesignRecord,
    DesignRevisionRecord,
    DraftState,
)
from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.artifacts import ArtifactRef
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope

#: MySQL ``ER_DUP_ENTRY``：只有它是"同内容重复提交"，其它 IntegrityError 仍是故障。
DUPLICATE_ENTRY = 1062

DESIGN_LIST_LIMIT = 100
REVISION_LIST_LIMIT = 200
_MESSAGE_LIMIT = 500

_DESIGN_COLUMNS = (
    "design_id, scope_key, tenant_id, project_id, workspace_id, owner_subject, "
    "design_key, source, status, display_name, top_module, head_revision_id, head_seq, "
    "draft_version, draft_checksum, draft_updated_by, draft_updated_at, created_by, "
    "created_at, updated_at, archived_at"
)

#: revision 表只有 ``scope_key``（文档 §4.1）：作用域五元组以设计行为准，
#: 读取时由调用方传入的 :class:`ResourceScope` 填充，避免同一作用域存两份。
_REVISION_COLUMNS = (
    "design_revision_id, scope_key, design_id, seq, parent_revision_id, snapshot_hash, "
    "files_digest, manifest_ref_json, design_config_hash, entry_file, top_module, "
    "verification_package, file_count, total_bytes, message, created_by, created_at"
)

#: 派生文件索引的插入语句（阶段十三 P2-A）；只在调用方事务内执行。
_INSERT_FILE_SQL = (
    "INSERT INTO platform_design_files "
    "(design_revision_id, path, scope_key, design_id, seq, role, file_digest, "
    " size_bytes, artifact_json, created_at) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)


def require_legacy_draft_authority(
    db: PlatformDatabase, conn: Any, scope: ResourceScope, design_id: str,
) -> None:
    """调用方先锁 Design 行；已切换的设计不能从旧草稿入口写入或提交。"""
    marker = db.fetch_one(conn, "SELECT migration FROM platform_schema_migrations WHERE migration=%s",
                          ("unified_12_asset_metadata",))
    if marker is None:
        return
    metadata = db.fetch_one(conn, "SELECT draft_authority FROM platform_design_metadata "
                            "WHERE scope_key=%s AND design_id=%s", (scope.scope_key, design_id))
    if metadata is not None and metadata["draft_authority"] != "legacy":
        raise ConflictError("该设计已切换独立草稿，请使用 IDE 版本契约")


def insert_design_file_rows(
    conn: Any,
    *,
    scope: ResourceScope,
    revision: DesignRevisionRecord,
    rows: Sequence[DesignFileRow],
    unified: bool = False,
) -> None:
    """在调用方事务内批量写索引行；异常直接上抛，由事务上下文整体回滚。"""

    if len(rows) != revision.file_count:
        raise ArtifactIntegrityError(
            "索引行数与 revision.file_count 不一致",
            expected=revision.file_count,
            actual=len(rows),
        )
    if not rows:
        return
    params = [
        (
            revision.design_revision_id,
            row.path,
            scope.scope_key,
            revision.design_id,
            revision.seq,
            row.role,
            row.file_digest,
            row.size_bytes,
            json.dumps(row.artifact.model_dump(mode="json"), ensure_ascii=False),
            _naive(revision.created_at),
        )
        for row in rows
    ]
    sql = _INSERT_FILE_SQL
    if unified:
        sql = sql.replace("platform_design_files", "platform_unified_design_files")
    with conn.cursor() as cursor:
        cursor.executemany(sql, params)


class _DuplicateSnapshot(Exception):
    """并发提交同一内容：事务已回滚，外层回读既有行即可。"""


def _naive(value: datetime | None) -> datetime | None:
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _row_scope(row: Mapping[str, Any]) -> ResourceScope:
    return ResourceScope.workspace_scope(
        str(row["tenant_id"]),
        str(row["project_id"]),
        str(row["workspace_id"]),
        str(row["owner_subject"]),
    )


def _row_design(row: Mapping[str, Any]) -> DesignRecord:
    return DesignRecord(
        design_id=str(row["design_id"]),
        scope=_row_scope(row),
        design_key=str(row["design_key"]),
        source=str(row["source"]),  # type: ignore[arg-type]
        status=str(row["status"]),  # type: ignore[arg-type]
        display_name=str(row["display_name"]),
        top_module=str(row["top_module"]),
        head_revision_id=row["head_revision_id"],
        head_seq=int(row["head_seq"]),
        draft_version=int(row["draft_version"]),
        draft_checksum=row["draft_checksum"],
        created_by=str(row["created_by"]),
        created_at=_aware(row["created_at"]) or datetime.now(UTC),
        updated_at=_aware(row["updated_at"]) or datetime.now(UTC),
        draft_updated_by=row["draft_updated_by"],
        draft_updated_at=_aware(row["draft_updated_at"]),
        archived_at=_aware(row["archived_at"]),
    )


def _row_revision(row: Mapping[str, Any], scope: ResourceScope) -> DesignRevisionRecord:
    return DesignRevisionRecord(
        design_revision_id=str(row["design_revision_id"]),
        scope=scope,
        design_id=str(row["design_id"]),
        seq=int(row["seq"]),
        snapshot_hash=str(row["snapshot_hash"]),
        files_digest=str(row["files_digest"]),
        design_config_hash=str(row["design_config_hash"]),
        manifest_ref=ArtifactRef.model_validate(json.loads(row["manifest_ref_json"])),
        entry_file=str(row["entry_file"]),
        top_module=str(row["top_module"]),
        verification_package=str(row["verification_package"]),
        file_count=int(row["file_count"]),
        total_bytes=int(row["total_bytes"]),
        created_by=str(row["created_by"]),
        created_at=_aware(row["created_at"]) or datetime.now(UTC),
        parent_revision_id=row["parent_revision_id"],
        message=str(row["message"]),
        restored_from=row.get("restored_from"),
        manifest_identity_required=bool(row.get("manifest_identity_required")),
    )


class DesignStore:
    """``platform_designs`` / ``platform_design_revisions`` 的读写入口。"""

    _design_columns = _DESIGN_COLUMNS
    _revision_columns = _REVISION_COLUMNS
    _revision_table = "platform_design_revisions"
    _ordinary_revisions = ""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    # ------------------------------------------------------------------ 设计

    def create(
        self,
        record: DesignRecord,
        *,
        draft: DesignDraftBody | None = None,
    ) -> DesignRecord:
        """登记新设计；``design_key`` 在 scope 内唯一，重复即冲突。"""

        if not record.scope.executable:
            raise InvalidRequestError("设计只属于工作区级作用域")
        if not record.design_key:
            raise InvalidRequestError("design_key 不能为空")
        if draft is not None and draft.design_id != record.design_id:
            raise InvalidRequestError("草稿的 design_id 与设计不一致")
        draft_json = None if draft is None else json.dumps(draft.payload(), ensure_ascii=False)
        draft_checksum = None if draft is None else draft.checksum()
        scope = record.scope
        try:
            with self._db.transaction() as conn:
                existing = self._db.fetch_one(
                    conn,
                    "SELECT design_id FROM platform_designs WHERE scope_key = %s AND design_key = %s",
                    (scope.scope_key, record.design_key),
                )
                if existing is not None:
                    raise ConflictError(
                        "design_key 已存在", design_key=record.design_key, scope_key=scope.scope_key
                    )
                self._db.execute(
                    conn,
                    "INSERT INTO platform_designs "
                    "(design_id, scope_key, tenant_id, project_id, workspace_id, owner_subject, "
                    " design_key, source, status, display_name, top_module, head_revision_id, "
                    " head_seq, draft_json, draft_checksum, draft_version, draft_updated_by, "
                    " draft_updated_at, created_by, created_at, updated_at, archived_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, 0, %s, %s, 0, "
                    " %s, %s, %s, %s, %s, NULL)",
                    (
                        record.design_id,
                        scope.scope_key,
                        scope.tenant,
                        scope.project,
                        scope.workspace,
                        scope.owner,
                        record.design_key,
                        record.source,
                        record.status,
                        record.display_name,
                        record.top_module,
                        draft_json,
                        draft_checksum,
                        record.created_by if draft is not None else None,
                        _naive(record.created_at) if draft is not None else None,
                        record.created_by,
                        _naive(record.created_at),
                        _naive(record.updated_at),
                    ),
                )
        except pymysql.err.IntegrityError as exc:
            if exc.args and exc.args[0] == DUPLICATE_ENTRY:
                raise ConflictError("设计已存在（design_id 冲突）", design_id=record.design_id) from exc
            raise StorageBackendError("登记设计失败", error=str(exc)) from exc
        stored = self.get(scope=scope, design_id=record.design_id)
        if stored is None:  # pragma: no cover - 刚插入
            raise ConflictError("设计写入后不可见", design_id=record.design_id)
        return stored

    def get(self, *, scope: ResourceScope, design_id: str) -> DesignRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {self._design_columns} FROM platform_designs "
                " WHERE design_id = %s AND scope_key = %s",
                (design_id, scope.scope_key),
            )
        return None if row is None else _row_design(row)

    def get_by_key(self, *, scope: ResourceScope, design_key: str) -> DesignRecord | None:
        if not re.fullmatch(DESIGN_KEY_RE, design_key or ""):
            raise InvalidRequestError("design_key 非法", design_key=design_key)
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {self._design_columns} FROM platform_designs "
                " WHERE scope_key = %s AND design_key = %s",
                (scope.scope_key, design_key),
            )
        return None if row is None else _row_design(row)

    def list(
        self, *, scope: ResourceScope, limit: int = 50, include_archived: bool = False
    ) -> tuple[DesignRecord, ...]:
        if not 1 <= limit <= DESIGN_LIST_LIMIT:
            raise InvalidRequestError("limit 必须在 1..100", limit=limit)
        clause = "" if include_archived else " AND status = 'active'"
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {self._design_columns} FROM platform_designs "
                f" WHERE scope_key = %s{clause} ORDER BY updated_at DESC LIMIT %s",
                (scope.scope_key, limit),
            )
        return tuple(_row_design(row) for row in rows)

    # ------------------------------------------------------------------ 草稿

    def draft(self, *, scope: ResourceScope, design_id: str) -> DraftState | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT draft_json, draft_checksum, draft_version, draft_updated_by, "
                " draft_updated_at FROM platform_designs "
                " WHERE design_id = %s AND scope_key = %s",
                (design_id, scope.scope_key),
            )
        if row is None:
            raise ResourceNotFoundError("设计不存在", design_id=design_id)
        if row["draft_json"] is None:
            return None
        body = DesignDraftBody.model_validate(json.loads(row["draft_json"]))
        return DraftState(
            body=body,
            checksum=str(row["draft_checksum"]),
            version=int(row["draft_version"]),
            updated_by=row["draft_updated_by"],
            updated_at=_aware(row["draft_updated_at"]),
        )

    def put_draft(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        body: DesignDraftBody,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> DraftState:
        """乐观锁保存草稿；版本不符返回 409 语义，绝不覆盖别人刚写的草稿。"""

        if body.design_id != design_id:
            raise InvalidRequestError("草稿的 design_id 与请求不一致")
        checksum = body.checksum()
        with self._db.transaction() as conn:
            self._db.fetch_one(conn, "SELECT design_id FROM platform_designs "
                               "WHERE scope_key=%s AND design_id=%s FOR UPDATE", (scope.scope_key, design_id))
            require_legacy_draft_authority(self._db, conn, scope, design_id)
            from app.design.collaboration import require_checkout
            require_checkout(self._db, conn, scope, design_id, actor)
            changed = self._db.execute(
                conn,
                "UPDATE platform_designs SET draft_json = %s, draft_checksum = %s, "
                " draft_version = draft_version + 1, draft_updated_by = %s, "
                " draft_updated_at = %s, updated_at = %s "
                " WHERE design_id = %s AND scope_key = %s AND status = 'active' "
                " AND draft_version = %s",
                (
                    json.dumps(body.payload(), ensure_ascii=False),
                    checksum,
                    actor,
                    _naive(now),
                    _naive(now),
                    design_id,
                    scope.scope_key,
                    expected_version,
                ),
            )
            if changed == 0:
                current = self._db.fetch_one(
                    conn,
                    "SELECT status, draft_version FROM platform_designs "
                    " WHERE design_id = %s AND scope_key = %s",
                    (design_id, scope.scope_key),
                )
                if current is None:
                    raise ResourceNotFoundError("设计不存在", design_id=design_id)
                if str(current["status"]) != "active":
                    raise ConflictError("设计已归档，不能修改草稿", design_id=design_id)
                raise ConflictError(
                    "草稿已被他人修改，请重新加载后再保存",
                    expected=expected_version,
                    actual=int(current["draft_version"]),
                )
        return DraftState(
            body=body, checksum=checksum, version=expected_version + 1, updated_by=actor, updated_at=now
        )

    # ------------------------------------------------------------------ 提交

    def commit_revision(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        revision: DesignRevisionRecord,
        files: Sequence[DesignFileRow],
        expected_draft_version: int,
    ) -> CommitResult:
        """字节先行之后调用：单事务插入 revision、文件索引并推进 head。

        索引行与 revision 行同生共死：索引写失败整事务回滚，绝不留下
        "revision 在、文件查不到"的中间态。索引是派生数据，可由
        :class:`app.design.file_index.DesignIndexService` 从 manifest 重建。

        三种非异常结果：``created=True``（新 revision）、``created=False``
        （同内容幂等命中既有行）。冲突一律抛 :class:`ConflictError`，事务整体回滚。
        """

        if revision.scope.scope_key != scope.scope_key or revision.design_id != design_id:
            raise InvalidRequestError("revision 的 scope/design 与请求不一致")
        try:
            with self._db.transaction() as conn:
                self._db.require_legacy_revision_writable(conn)
                self._db.fetch_one(conn, "SELECT design_id FROM platform_designs "
                                   "WHERE scope_key=%s AND design_id=%s FOR UPDATE", (scope.scope_key, design_id))
                require_legacy_draft_authority(self._db, conn, scope, design_id)
                from app.design.collaboration import require_checkout
                require_checkout(self._db, conn, scope, design_id, revision.created_by)
                existing = self._db.fetch_one(
                    conn,
                    f"SELECT {_REVISION_COLUMNS} FROM platform_design_revisions "
                    " WHERE design_id = %s AND snapshot_hash = %s",
                    (design_id, revision.snapshot_hash),
                )
                if existing is not None:
                    return CommitResult(revision=_row_revision(existing, scope), created=False)
                design = self._db.fetch_one(
                    conn,
                    "SELECT scope_key, status, head_revision_id, head_seq, draft_version "
                    " FROM platform_designs WHERE design_id = %s AND scope_key = %s FOR UPDATE",
                    (design_id, scope.scope_key),
                )
                if design is None:
                    raise ResourceNotFoundError("设计不存在", design_id=design_id)
                if str(design["status"]) != "active":
                    raise ConflictError("设计已归档，不能再提交 revision", design_id=design_id)
                if int(design["draft_version"]) != expected_draft_version:
                    raise ConflictError(
                        "草稿已变化，请重新加载后再提交",
                        expected=expected_draft_version,
                        actual=int(design["draft_version"]),
                    )
                head_seq = int(design["head_seq"])
                if revision.seq != head_seq + 1:
                    raise ConflictError(
                        "seq 必须等于 head_seq + 1", expected=head_seq + 1, actual=revision.seq
                    )
                if revision.parent_revision_id != design["head_revision_id"]:
                    raise ConflictError(
                        "parent_revision_id 必须等于当前 head",
                        expected=design["head_revision_id"],
                        actual=revision.parent_revision_id,
                    )
                try:
                    with conn.cursor() as cursor:
                        cursor.execute(
                            "INSERT INTO platform_design_revisions "
                            "(design_revision_id, scope_key, design_id, seq, parent_revision_id, "
                            " snapshot_hash, files_digest, manifest_ref_json, design_config_hash, "
                            " entry_file, top_module, verification_package, file_count, total_bytes, "
                            " message, created_by, created_at) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                            " %s, %s)",
                            (
                                revision.design_revision_id,
                                scope.scope_key,
                                design_id,
                                revision.seq,
                                revision.parent_revision_id,
                                revision.snapshot_hash,
                                revision.files_digest,
                                json.dumps(
                                    revision.manifest_ref.model_dump(mode="json"), ensure_ascii=False
                                ),
                                revision.design_config_hash,
                                revision.entry_file,
                                revision.top_module,
                                revision.verification_package,
                                revision.file_count,
                                revision.total_bytes,
                                revision.message[:_MESSAGE_LIMIT],
                                revision.created_by,
                                _naive(revision.created_at),
                            ),
                        )
                except pymysql.err.IntegrityError as exc:
                    if exc.args and exc.args[0] == DUPLICATE_ENTRY:
                        raise _DuplicateSnapshot from exc
                    raise StorageBackendError("写入 revision 失败", error=str(exc)) from exc
                try:
                    insert_design_file_rows(conn, scope=scope, revision=revision, rows=files)
                except pymysql.err.IntegrityError as exc:
                    # 索引冲突（如同批重复 path）不是幂等命中：必须整事务回滚。
                    raise StorageBackendError("写入文件索引失败", error=str(exc)) from exc
                advanced = self._db.execute(
                    conn,
                    "UPDATE platform_designs SET head_revision_id = %s, head_seq = %s, "
                    " draft_version = draft_version + 1, updated_at = %s "
                    " WHERE design_id = %s AND status = 'active' AND draft_version = %s "
                    " AND head_seq < %s",
                    (
                        revision.design_revision_id,
                        revision.seq,
                        _naive(revision.created_at),
                        design_id,
                        expected_draft_version,
                        revision.seq,
                    ),
                )
                if advanced == 0:
                    raise ConflictError(
                        "head 推进失败（并发提交或草稿已变化），请重新提交",
                        design_id=design_id,
                        expected_seq=revision.seq,
                    )
        except _DuplicateSnapshot:
            # 并发同内容：事务已回滚，回读赢家的那一行，按幂等返回。
            stored = self.revision_by_snapshot(
                scope=scope, design_id=design_id, snapshot_hash=revision.snapshot_hash
            )
            if stored is None:  # pragma: no cover - 唯一键冲突后必然可见
                raise ConflictError("并发提交后回读不到 revision", design_id=design_id) from None
            return CommitResult(revision=stored, created=False)
        stored = self.get_revision(scope=scope, revision_id=revision.design_revision_id)
        if stored is None:  # pragma: no cover - 刚插入
            raise ConflictError("revision 写入后不可见", design_id=design_id)
        return CommitResult(revision=stored, created=True)

    # ------------------------------------------------------------------ 读取

    def get_revision(
        self, *, scope: ResourceScope, revision_id: str
    ) -> DesignRevisionRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {self._revision_columns} FROM {self._revision_table} "
                " WHERE design_revision_id = %s AND scope_key = %s",
                (revision_id, scope.scope_key),
            )
        return None if row is None else _row_revision(row, scope)

    def revision_by_snapshot(
        self, *, scope: ResourceScope, design_id: str, snapshot_hash: str
    ) -> DesignRevisionRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {self._revision_columns} FROM {self._revision_table} "
                f" WHERE design_id = %s AND snapshot_hash = %s AND scope_key = %s{self._ordinary_revisions}",
                (design_id, snapshot_hash, scope.scope_key),
            )
        return None if row is None else _row_revision(row, scope)

    def head(self, *, scope: ResourceScope, design_id: str) -> DesignRevisionRecord | None:
        design = self.get(scope=scope, design_id=design_id)
        if design is None or design.head_revision_id is None:
            return None
        return self.get_revision(scope=scope, revision_id=design.head_revision_id)

    def list_revisions(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        limit: int = 50,
        before_seq: int | None = None,
    ) -> tuple[DesignRevisionRecord, ...]:
        if not 1 <= limit <= REVISION_LIST_LIMIT:
            raise InvalidRequestError(f"limit 必须在 1..{REVISION_LIST_LIMIT}", limit=limit)
        clause = "" if before_seq is None else " AND seq < %s"
        params: tuple[Any, ...] = (
            (design_id, scope.scope_key, limit)
            if before_seq is None
            else (design_id, scope.scope_key, before_seq, limit)
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {self._revision_columns} FROM {self._revision_table} "
                f" WHERE design_id = %s AND scope_key = %s{clause} ORDER BY seq DESC LIMIT %s",
                params,
            )
        return tuple(_row_revision(row, scope) for row in rows)

    def count_revisions(self, *, scope: ResourceScope, design_id: str) -> int:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT COUNT(*) AS total FROM {self._revision_table} "
                " WHERE design_id = %s AND scope_key = %s",
                (design_id, scope.scope_key),
            )
        return 0 if row is None else int(row["total"])


__all__ = [
    "DESIGN_LIST_LIMIT",
    "DUPLICATE_ENTRY",
    "REVISION_LIST_LIMIT",
    "DesignStore",
    "insert_design_file_rows",
]
