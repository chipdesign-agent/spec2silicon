"""在既有统一 ledger 上提交 identity2；双草稿、head、附件、审计同事务。"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.design.asset_store import DraftAssetStore
from app.design.draft_assets import PreparedDraft
from app.design.ledger import HEAD_TABLE, RevisionLedgerStore, RevisionOperation, _add_row, _revision_values
from app.design.models import CommitResult, DesignFileRow, DesignRevisionRecord
from app.design.revision_assets import AssetRevisionSnapshot, DraftPreconditions, DraftRestoreReceipt
from app.design.store import REVISION_LIST_LIMIT, _naive, _row_revision, insert_design_file_rows
from app.errors import ConflictError, InvalidRequestError
from app.models.artifacts import ArtifactRef
from app.persistence.ide_operations import IdeOperation, IdeOperationStore
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope


@dataclass(frozen=True)
class RevisionAttachment:
    role: str
    path: str
    artifact: ArtifactRef


def revision_attachments(snapshot: AssetRevisionSnapshot) -> tuple[RevisionAttachment, ...]:
    return (
        RevisionAttachment("source_draft", "source.json", snapshot.source_ref.manifest),
        RevisionAttachment("structure_document", "structure.json", snapshot.structure_ref.manifest),
        *(RevisionAttachment("generation_mapping", item.path, item.mapping) for item in snapshot.source.generation),
        *(RevisionAttachment(item.role, item.path, item.artifact) for item in snapshot.source.assets),
    )


class AssetRevisionStore(RevisionLedgerStore):
    def __init__(self, database: PlatformDatabase) -> None:
        super().__init__(database)
        self.drafts = DraftAssetStore(database)
        self.operations = IdeOperationStore(database)

    def commit_assets(self, *, scope: ResourceScope, snapshot: AssetRevisionSnapshot,
                      operation: RevisionOperation, expected: DraftPreconditions | None,
                      expected_structure: tuple[int, str] | None = None) -> CommitResult:
        revision = snapshot.revision
        design_id = revision.design_id
        derived = expected is None and operation.key.startswith("derived:")
        if (revision.scope != scope or not revision.manifest_identity_required
                or operation.kind != "commit"
                or not (derived or (expected is not None and operation.key.startswith("ide:")))):
            raise InvalidRequestError("资产 Revision 身份或操作不合法")
        if derived and (revision.parent_revision_id is None or snapshot.source_ref.version != 0):
            raise InvalidRequestError("派生 Revision 必须固定父版本和独立候选文档")
        actual_heads = {"source": (snapshot.source_ref.version, snapshot.source_ref.checksum),
                        "structure": (snapshot.structure_ref.version, snapshot.structure_ref.checksum)}
        if expected is not None and expected.heads() != actual_heads:
            raise InvalidRequestError("Revision 未固定指定双草稿版本")
        db = self._db
        with db.transaction() as conn:
            self.drafts._lock_design(conn, scope, design_id, revision.created_by)
            self.drafts._check_authority(conn, scope, design_id)
            prior = self._lookup(conn, scope, design_id, operation)
            if prior is not None:
                return CommitResult(prior, False)
            if expected is not None:
                self.drafts.require_heads(conn, scope, design_id, expected.heads())
            elif expected_structure is not None:
                self.drafts.require_heads(conn, scope, design_id, {"structure": expected_structure})
            head = db.fetch_one(conn, f"SELECT head_revision_id,head_seq FROM {HEAD_TABLE} "
                                "WHERE scope_key=%s AND design_id=%s FOR UPDATE", (scope.scope_key, design_id))
            parent, seq = (head["head_revision_id"], int(head["head_seq"])) if head else (None, 0)
            if revision.parent_revision_id != parent or revision.seq != seq + 1:
                raise ConflictError("Revision head 已变化，请重新提交")
            _add_row(db, conn, _revision_values(revision, operation))
            files = tuple(DesignFileRow(item.path, item.role, item.file_digest, item.size_bytes, item.artifact)
                          for item in snapshot.source.files)
            insert_design_file_rows(conn, scope=scope, revision=revision, rows=files, unified=True)
            for item in revision_attachments(snapshot):
                db.execute(conn, "INSERT INTO platform_revision_attachments "
                           "(design_revision_id,scope_key,design_id,role,path,artifact_ref_json,checksum,"
                           "source_version,structure_version) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                           (revision.design_revision_id, scope.scope_key, design_id, item.role, item.path,
                            item.artifact.model_dump_json(), item.artifact.checksum,
                            snapshot.source_ref.version, snapshot.structure_ref.version))
            db.execute(conn, f"INSERT INTO {HEAD_TABLE} (design_id,scope_key,head_revision_id,head_seq) "
                       "VALUES (%s,%s,%s,%s) ON DUPLICATE KEY UPDATE head_revision_id=VALUES(head_revision_id),"
                       "head_seq=VALUES(head_seq)",
                       (design_id, scope.scope_key, revision.design_revision_id, revision.seq))
            # 顶层模块属于已提交的源码配置，设计索引始终反映当前版本。
            db.execute(conn, "UPDATE platform_designs SET top_module=%s,updated_at=%s "
                       "WHERE scope_key=%s AND design_id=%s",
                       (revision.top_module, _naive(revision.created_at), scope.scope_key, design_id))
            self.drafts._audit(conn, scope, design_id, revision.created_by, revision.created_at, "commit_assets",
                               {"revision_id": revision.design_revision_id, "snapshot_hash": revision.snapshot_hash})
        return CommitResult(revision, True)

    def list_revisions_page(self, *, scope: ResourceScope, design_id: str, limit: int,
                            before_seq: int | None = None) -> tuple[DesignRevisionRecord, ...]:
        """IDE 历史分页：与 ``get_revision`` 同口径（不过滤 ``operation_kind``），可多取一条探测下一页。

        ``DesignStore.list_revisions`` 会套用 ``_ordinary_revisions``，把 restore-commit 产生的
        Revision 从历史里抹掉；单读却能读到它们。历史列表必须与单读一致，否则 head 可能不在列表中。
        """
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

    def restore_drafts(self, *, scope: ResourceScope, design_id: str, source: PreparedDraft,
                       structure: PreparedDraft, expected: DraftPreconditions, actor: str,
                       now: datetime, operation: IdeOperation) -> dict:
        if source.kind != "source" or structure.kind != "structure" or source.base_revision_id is None:
            raise InvalidRequestError("恢复必须固定来源 Revision 和双草稿")
        if (operation.scope_key != scope.scope_key or operation.actor != actor
                or operation.operation != "restore_drafts"):
            raise InvalidRequestError("恢复操作身份不一致")
        for prepared in (source, structure):
            self.drafts._check_prepared(prepared, design_id)
        with self._db.transaction() as conn:
            self.drafts._lock_design(conn, scope, design_id, actor)
            self.drafts._check_authority(conn, scope, design_id)
            prior = self.operations.lookup(conn, operation)
            if prior is not None:
                return prior
            self.drafts.require_heads(conn, scope, design_id, expected.heads())
            self.drafts._check_base(conn, scope, source)
            self.drafts._check_base(conn, scope, structure)
            states = tuple(self.drafts._insert(conn, scope, prepared, version + 1, actor, now, initial=False)
                           for prepared, version in ((source, expected.source_version),
                                                     (structure, expected.structure_version)))
            receipt = DraftRestoreReceipt(
                design_id=design_id, revision_id=source.base_revision_id,
                source_version=states[0].version, source_checksum=source.checksum,
                structure_version=states[1].version, structure_checksum=structure.checksum,
            ).model_dump(mode="json")
            self.operations.insert(conn, operation, receipt, now)
            self.drafts._audit(conn, scope, design_id, actor, now, "restore_drafts", receipt)
        return receipt
