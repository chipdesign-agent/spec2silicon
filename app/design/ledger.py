"""统一 Revision 账本：按操作幂等、按版本编号推进 head。"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import pymysql

from app.design.models import CommitResult, DesignDraftBody, DesignFileRow, DesignRevisionRecord
from app.design.store import (
    _DESIGN_COLUMNS,
    _REVISION_COLUMNS,
    DesignStore,
    _naive,
    _row_revision,
    insert_design_file_rows,
    require_legacy_draft_authority,
)
from app.errors import ConfigurationError, ConflictError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import normalize_checksum
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope

LEDGER_CHECKPOINT = "revision-ledger-backfill-v1"
REVISION_TABLE = "platform_unified_revisions"
HEAD_TABLE = "platform_unified_design_heads"
_LEDGER_COLUMNS = (
    f"{_REVISION_COLUMNS}, restored_from, operation_kind, operation_key, "
    "operation_checksum, manifest_identity_required"
)
_HEAD_FILTER = "WHERE h.design_id=platform_designs.design_id AND h.scope_key=platform_designs.scope_key"


@dataclass(frozen=True)
class RevisionOperation:
    kind: Literal["commit", "restore"]
    key: str
    checksum: str

    def __post_init__(self) -> None:
        if self.kind not in {"commit", "restore"} or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", self.key):
            raise InvalidRequestError("Revision 幂等键不合法")
        if normalize_checksum(self.checksum) != self.checksum:
            raise InvalidRequestError("Revision 幂等指纹不合法")


def _add_row(db: PlatformDatabase, conn: Any, row: dict[str, Any]) -> None:
    keys = tuple(_LEDGER_COLUMNS.split(", "))
    placeholders = ",".join("%s" for _ in keys)
    db.execute(conn, f"INSERT INTO {REVISION_TABLE} ({_LEDGER_COLUMNS}) VALUES ({placeholders})",
               tuple(row[key] for key in keys))


class RevisionLedgerStore(DesignStore):
    """在独立 scratch 中显式切换；禁止回退到旧版本作为新 head。"""

    _design_columns = _DESIGN_COLUMNS.replace(
        "head_revision_id, head_seq,",
        f"(SELECT h.head_revision_id FROM {HEAD_TABLE} h {_HEAD_FILTER}) AS head_revision_id, "
        f"COALESCE((SELECT h.head_seq FROM {HEAD_TABLE} h {_HEAD_FILTER}), 0) AS head_seq,",
    )
    _revision_table = REVISION_TABLE
    _revision_columns = _LEDGER_COLUMNS
    _ordinary_revisions = " AND operation_kind='commit'"

    def __init__(self, database: PlatformDatabase) -> None:
        super().__init__(database)
        database.ensure_unified_schema()
        with database.connection() as conn:
            ready = database.fetch_one(
                conn, "SELECT checkpoint FROM platform_unified_checkpoints WHERE checkpoint=%s",
                (LEDGER_CHECKPOINT,),
            )
            if ready is None:
                # 检查点存在是为了保证**存量** revision 已完成回填。
                # 全新库没有任何历史 revision，不需要回填，直接落检查点；
                # 有存量但缺检查点才是真正的半迁移状态，必须 fail-closed。
                legacy = database.fetch_one(
                    conn, f"SELECT COUNT(*) AS total FROM {REVISION_TABLE}",
                )
                if legacy is not None and int(legacy["total"]) > 0:
                    raise ConfigurationError("Revision 账本尚未完成验证回填")
                database.execute(
                    conn, "INSERT IGNORE INTO platform_unified_checkpoints (checkpoint) VALUES (%s)",
                    (LEDGER_CHECKPOINT,),
                )

    def commit_revision(
        self, *, scope: ResourceScope, design_id: str, revision: DesignRevisionRecord,
        files: Sequence[DesignFileRow], expected_draft_version: int,
        operation: RevisionOperation | None = None, restored_draft: DesignDraftBody | None = None,
        expected_draft_checksum: str | None = None,
    ) -> CommitResult:
        if scope.scope_key != revision.scope.scope_key or design_id != revision.design_id:
            raise InvalidRequestError("revision 不属于该设计或工作区")
        if not revision.manifest_identity_required:
            raise InvalidRequestError("新 Revision 必须有独立 manifest 身份")
        op = operation or RevisionOperation("commit", revision.snapshot_hash, revision.snapshot_hash)
        if op.kind == "restore":
            if not revision.restored_from or restored_draft is None or restored_draft.design_id != design_id:
                raise InvalidRequestError("恢复操作必须绑定来源 Revision 和已验证的草稿正文")
        elif (revision.restored_from is not None or restored_draft is not None or expected_draft_checksum is None
              or (not op.key.startswith("derived:")
                  and (op.key != revision.snapshot_hash or op.checksum != revision.snapshot_hash))):
            raise InvalidRequestError("普通提交必须内容幂等；服务端派生必须使用独立操作身份")
        try:
            with self._db.transaction() as conn:
                design = self._db.fetch_one(
                    conn, "SELECT status,draft_version,draft_checksum FROM platform_designs "
                    "WHERE design_id=%s AND scope_key=%s FOR UPDATE", (design_id, scope.scope_key),
                )
                if design is None:
                    raise ResourceNotFoundError("设计不存在", design_id=design_id)
                require_legacy_draft_authority(self._db, conn, scope, design_id)
                from app.design.collaboration import require_checkout
                require_checkout(self._db, conn, scope, design_id, revision.created_by)
                prior = self._lookup(conn, scope, design_id, op)
                if prior is not None:
                    return CommitResult(prior, False)
                if design["status"] != "active" or design["draft_version"] != expected_draft_version:
                    raise ConflictError("设计已归档或草稿版本改变", actual=design["draft_version"])
                if op.kind == "commit" and design["draft_checksum"] != expected_draft_checksum:
                    raise ConflictError("指定版本的草稿摘要不一致")
                head = self._db.fetch_one(
                    conn, f"SELECT head_revision_id,head_seq FROM {HEAD_TABLE} "
                    "WHERE design_id=%s AND scope_key=%s FOR UPDATE", (design_id, scope.scope_key),
                )
                parent = head["head_revision_id"] if head else None
                seq = int(head["head_seq"]) if head else 0
                if revision.parent_revision_id != parent or revision.seq != seq + 1:
                    raise ConflictError("Revision 的父版本或序号已变化", expected_seq=seq + 1)
                if revision.restored_from is not None:
                    origin = self._db.fetch_one(
                        conn, f"SELECT snapshot_hash FROM {REVISION_TABLE} "
                        "WHERE design_revision_id=%s AND design_id=%s AND scope_key=%s",
                        (revision.restored_from, design_id, scope.scope_key),
                    )
                    if origin is None or origin["snapshot_hash"] != revision.snapshot_hash:
                        raise ConflictError("恢复来源不再匹配指定快照")
                _add_row(self._db, conn, _revision_values(revision, op))
                insert_design_file_rows(conn, scope=scope, revision=revision, rows=files, unified=True)
                if head is None:
                    self._db.execute(conn, f"INSERT INTO {HEAD_TABLE} "
                                     "(design_id,scope_key,head_revision_id,head_seq) VALUES (%s,%s,%s,%s)",
                                     (design_id, scope.scope_key, revision.design_revision_id, revision.seq))
                else:
                    self._db.execute(conn, f"UPDATE {HEAD_TABLE} SET head_revision_id=%s,head_seq=%s "
                                     "WHERE design_id=%s AND scope_key=%s",
                                     (revision.design_revision_id, revision.seq, design_id, scope.scope_key))
                when = _naive(revision.created_at)
                if restored_draft is None:
                    self._db.execute(conn, "UPDATE platform_designs SET draft_version=draft_version+1,updated_at=%s "
                                     "WHERE design_id=%s AND scope_key=%s", (when, design_id, scope.scope_key))
                else:
                    self._db.execute(conn, "UPDATE platform_designs SET draft_version=draft_version+1,"
                                     "draft_json=%s,draft_checksum=%s,draft_updated_by=%s,draft_updated_at=%s,"
                                     "updated_at=%s WHERE design_id=%s AND scope_key=%s",
                                     (json.dumps(restored_draft.payload(), ensure_ascii=False),
                                      restored_draft.checksum(), revision.created_by, when, when, design_id,
                                      scope.scope_key))
        except pymysql.err.IntegrityError as exc:
            raise ConflictError("Revision 账本写入冲突；事务已回滚", design_id=design_id) from exc
        return CommitResult(revision, True)

    def prior_operation(self, scope: ResourceScope, design_id: str,
                        operation: RevisionOperation) -> DesignRevisionRecord | None:
        with self._db.connection() as conn:
            return self._lookup(conn, scope, design_id, operation)

    def _lookup(self, conn: Any, scope: ResourceScope, design_id: str,
                operation: RevisionOperation) -> DesignRevisionRecord | None:
        row = self._db.fetch_one(
            conn, f"SELECT {_LEDGER_COLUMNS} FROM {REVISION_TABLE} "
            " WHERE design_id=%s AND scope_key=%s AND operation_kind=%s AND operation_key=%s",
            (design_id, scope.scope_key, operation.kind, operation.key),
        )
        if row is None:
            return None
        if row["operation_checksum"] != operation.checksum:
            raise ConflictError("Revision 幂等键已用于不同请求")
        return _row_revision(row, scope)


def _revision_values(rev: DesignRevisionRecord, op: RevisionOperation) -> dict[str, Any]:
    return {
        "design_revision_id": rev.design_revision_id,
        "scope_key": rev.scope.scope_key,
        "design_id": rev.design_id,
        "seq": rev.seq,
        "parent_revision_id": rev.parent_revision_id,
        "snapshot_hash": rev.snapshot_hash,
        "files_digest": rev.files_digest,
        "manifest_ref_json": json.dumps(rev.manifest_ref.model_dump(mode="json"), ensure_ascii=False),
        "design_config_hash": rev.design_config_hash,
        "entry_file": rev.entry_file,
        "top_module": rev.top_module,
        "verification_package": rev.verification_package,
        "file_count": rev.file_count,
        "total_bytes": rev.total_bytes,
        "message": rev.message,
        "created_by": rev.created_by,
        "created_at": _naive(rev.created_at),
        "restored_from": rev.restored_from,
        "operation_kind": op.kind,
        "operation_key": op.key,
        "operation_checksum": op.checksum,
        "manifest_identity_required": rev.manifest_identity_required,
    }
