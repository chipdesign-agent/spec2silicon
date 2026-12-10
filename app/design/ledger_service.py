"""统一账本的普通提交和显式恢复提交。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from uuid import uuid4

from app.design.ledger import RevisionLedgerStore, RevisionOperation
from app.design.models import CommitResult, DesignDraftBody, DesignRecord
from app.design.service import DesignService, RevisionSnapshot
from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore, sha256_of


class RevisionLedgerService(DesignService):
    def __init__(self, store: RevisionLedgerStore, artifacts: ArtifactStore) -> None:
        super().__init__(store, artifacts.authoritative_view())
        self._ledger = store

    def read_revision(self, *, scope: ResourceScope, revision_id: str) -> RevisionSnapshot:
        """统一执行读取显式支持 identity2，保留完整身份而非重算成旧快照。"""
        from app.design.draft_assets import DraftArtifacts
        from app.design.revision_assets import execution_snapshot, read_asset_revision

        revision = self._ledger.get_revision(scope=scope, revision_id=revision_id)
        if revision is None:
            raise ResourceNotFoundError("Revision 不存在")
        manifest = self._load_manifest(revision)
        if manifest.get("schema_version") == 2:
            objects = DraftArtifacts(self._artifacts)
            return execution_snapshot(objects, read_asset_revision(objects, revision, manifest))
        return self.verify_revision_record(revision)

    def commit(
        self, *, scope: ResourceScope, design: DesignRecord, body: DesignDraftBody,
        expected_draft_version: int, actor: str, now: datetime, message: str = "",
        revision_id: str | None = None,
    ) -> CommitResult:
        current = self._current(scope, design)
        if body.design_id != current.design_id:
            raise InvalidRequestError("草稿不属于该设计")
        digest = body.to_identity(design_key=current.design_key).snapshot_hash
        operation = RevisionOperation("commit", digest, digest)
        prior = self._ledger.prior_operation(scope, current.design_id, operation)
        if prior is not None:
            return CommitResult(self.verify_revision_record(prior).revision, False)
        draft = self._ledger.draft(scope=scope, design_id=current.design_id)
        if draft is None or draft.version != expected_draft_version or draft.checksum != body.checksum():
            raise ConflictError("提交正文不是指定版本的服务端草稿")
        new_id = revision_id or uuid4().hex
        if not re.fullmatch(r"[0-9a-f]{32}", new_id):
            raise InvalidRequestError("无效的 Revision ID")
        rev, rows = self._materialize_revision(
            scope=scope, design=current, body=body, actor=actor, now=now, message=message,
            revision_id=new_id, unified=True,
        )
        return self._ledger.commit_revision(
            scope=scope, design_id=current.design_id, revision=rev, files=rows,
            expected_draft_version=expected_draft_version, operation=operation,
            expected_draft_checksum=body.checksum(),
        )

    def commit_derived(
        self, *, scope: ResourceScope, design: DesignRecord, body: DesignDraftBody,
        actor: str, now: datetime, message: str = "",
        operation: RevisionOperation | None = None, expected_parent: str | None = None,
    ) -> CommitResult:
        """服务端派生提交（Agent 补丁等）：不覆盖用户草稿，只推进账本。

        与普通提交同一套内容幂等（operation key = 新快照哈希）：同内容派生重放
        返回既有 Revision。草稿 CAS 以**当前库内草稿**为基准——正文一字不动，
        只 bump ``draft_version``；草稿在读取与事务之间被用户改过则 409。
        已切换 assets authority 的设计由 ``require_legacy_draft_authority``
        在事务内拒绝（fail-closed），不得从旧草稿入口派生。
        """

        current = self._current(scope, design)
        if body.design_id != current.design_id:
            raise InvalidRequestError("派生正文不属于该设计")
        if current.draft_checksum is None:
            raise ConflictError("设计没有可核对的草稿基准，不能派生提交")
        digest = body.to_identity(design_key=current.design_key).snapshot_hash
        operation = operation or RevisionOperation("commit", digest, digest)
        prior = self._ledger.prior_operation(scope, current.design_id, operation)
        if prior is not None:
            return CommitResult(self.verify_revision_record(prior).revision, False)
        if expected_parent is not None and current.head_revision_id != expected_parent:
            raise ConflictError("派生基准已被替换", reason="REVISION_REPLACED")
        new_id = uuid4().hex
        rev, rows = self._materialize_revision(
            scope=scope, design=current, body=body, actor=actor, now=now, message=message,
            revision_id=new_id, unified=True,
        )
        return self._ledger.commit_revision(
            scope=scope, design_id=current.design_id, revision=rev, files=rows,
            expected_draft_version=current.draft_version, operation=operation,
            expected_draft_checksum=current.draft_checksum,
        )

    def restore_commit(
        self, *, scope: ResourceScope, design: DesignRecord, revision_id: str,
        expected_draft_version: int, confirmation: bool, idempotency_key: str, actor: str,
        now: datetime, message: str = "",
    ) -> CommitResult:
        """已授权调用方确认后，将来源快照作为一个独立历史节点提交。"""
        if confirmation is not True:
            raise InvalidRequestError("需要显式确认恢复并提交")
        current = self._current(scope, design)
        snapshot = self.read_revision(scope=scope, revision_id=revision_id)
        if snapshot.revision.design_id != current.design_id:
            raise ResourceNotFoundError("来源 Revision 不属于该设计")
        checksum = sha256_of(json.dumps(
            [actor, revision_id, expected_draft_version, message], ensure_ascii=False, separators=(",", ":"),
        ).encode())
        operation = RevisionOperation("restore", idempotency_key, checksum)
        prior = self._ledger.prior_operation(scope, current.design_id, operation)
        if prior is not None:
            return CommitResult(self.verify_revision_record(prior).revision, False)
        if current.draft_version != expected_draft_version:
            raise ConflictError("草稿已变化，必须重新确认恢复", actual=current.draft_version)
        new_id = uuid4().hex
        body = snapshot.body.model_copy(update={"base_revision_id": new_id})
        refs = {entry["path"]: ArtifactRef.model_validate(entry["artifact"])
                for entry in snapshot.manifest["files"]}
        rev, rows = self._materialize_revision(
            scope=scope, design=current, body=body, actor=actor, now=now, message=message,
            revision_id=new_id, unified=True, restored_from=revision_id, files_by_path=refs,
        )
        return self._ledger.commit_revision(
            scope=scope, design_id=current.design_id, revision=rev, files=rows,
            expected_draft_version=expected_draft_version, operation=operation, restored_draft=body,
        )

    def _current(self, scope: ResourceScope, design: DesignRecord) -> DesignRecord:
        if design.scope.scope_key != scope.scope_key:
            raise ResourceNotFoundError("设计不属于指定工作区")
        current = self._ledger.get(scope=scope, design_id=design.design_id)
        if current is None:
            raise ResourceNotFoundError("设计不存在")
        return current
