"""资产 Revision 提交/读取/恢复；所有对象 IO 在 MySQL 行锁之外。"""

import re
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from app.design.asset_revision_store import AssetRevisionStore
from app.design.asset_service import DraftAssetService
from app.design.asset_store import AssetDraftState
from app.design.ledger import RevisionOperation
from app.design.ledger_service import RevisionLedgerService
from app.design.models import CommitResult, DesignRevisionRecord
from app.design.revision_assets import (
    AssetCommitRequest,
    AssetRevisionSnapshot,
    DraftPreconditions,
    DraftRestoreReceipt,
    RevisionDraftRef,
    read_asset_revision,
    revision_identity,
)
from app.design.service import RevisionSnapshot, build_manifest, design_namespace
from app.design.source_draft import SourceDraft
from app.design.structure import StructureDocument
from app.errors import ArtifactIntegrityError, InvalidRequestError, PreconditionFailedError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.ide_operations import IdeOperation
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore


@dataclass(frozen=True)
class DraftRestorePreview:
    source_state: AssetDraftState
    structure_state: AssetDraftState
    target_source: SourceDraft
    target_structure: StructureDocument


class AssetRevisionService:
    def __init__(self, database: PlatformDatabase, artifacts: ArtifactStore) -> None:
        self.store = AssetRevisionStore(database)
        self.drafts = DraftAssetService(database, artifacts)
        self.objects = self.drafts.documents
        self.legacy = RevisionLedgerService(self.store, artifacts)

    @staticmethod
    def _operation(scope: ResourceScope, design_id: str, actor: str, key: str,
                   request: AssetCommitRequest) -> RevisionOperation:
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
            raise InvalidRequestError("Revision Idempotency-Key 不合法")
        context = {"scope": scope.scope_key, "design_id": design_id, "actor": actor, "operation": "ide_commit"}
        return RevisionOperation("commit", "ide:" + text_bundle_digest({**context, "key": key})[7:],
                                 text_bundle_digest({**context, "request": request.model_dump(mode="json")}))

    def commit(self, *, scope: ResourceScope, design_id: str, request: AssetCommitRequest,
               idempotency_key: str, actor: str, now: datetime) -> CommitResult:
        request = AssetCommitRequest.model_validate(request.model_dump(mode="json"))
        self.drafts._actor(actor)
        self.drafts._design(scope, design_id, write=True)
        operation = self._operation(scope, design_id, actor, idempotency_key, request)
        prior = self.store.prior_operation(scope, design_id, operation)
        if prior is not None:
            self.read(scope=scope, design_id=design_id, revision_id=prior.design_revision_id)
            return CommitResult(prior, False)
        source_state, source = self.drafts.read(scope=scope, design_id=design_id, kind="source")
        graph_state, graph = self.drafts.read(scope=scope, design_id=design_id, kind="structure")
        actual = {"source": (source_state.version, source_state.prepared.checksum),
                  "structure": (graph_state.version, graph_state.prepared.checksum)}
        if request.heads() != actual:
            raise PreconditionFailedError("提交的双草稿版本或摘要已变化")
        design = self.store.get(scope=scope, design_id=design_id)
        if design is None:
            raise ResourceNotFoundError("设计不存在")
        try:
            identity = revision_identity(source, graph, design.design_key)
        except ValueError as exc:
            raise InvalidRequestError("双草稿尚不满足 Revision 契约", reason=str(exc)) from exc
        source_ref, structure_ref = RevisionDraftRef.from_state(source_state), RevisionDraftRef.from_state(graph_state)
        revision_id = uuid4().hex
        manifest = {
            **build_manifest(identity, seq=design.head_seq + 1, parent_revision_id=design.head_revision_id,
                             files_by_path={file.path: file.artifact for file in source.files},
                             created_by=actor, created_at=now, message=request.message),
            "design_revision_id": revision_id, "restored_from": None,
            "drafts": {"source": source_ref.model_dump(mode="json"),
                       "structure": structure_ref.model_dump(mode="json")},
        }
        ref = self.objects.artifacts.put_json(run_id=design_namespace(design_id), name=f"revision_{revision_id}",
                                             payload=manifest, filename="revision.json")
        revision = DesignRevisionRecord(
            design_revision_id=revision_id, scope=scope, design_id=design_id, seq=design.head_seq + 1,
            snapshot_hash=identity.snapshot_hash, files_digest=identity.files_digest,
            design_config_hash=identity.design_config_hash, manifest_ref=ref, entry_file=identity.entry_file,
            top_module=identity.top_module, verification_package=source.design_configuration.verification_package,
            file_count=len(source.files), total_bytes=sum(file.size_bytes for file in source.files),
            created_by=actor, created_at=now, parent_revision_id=design.head_revision_id, message=request.message,
            manifest_identity_required=True,
        )
        verified = read_asset_revision(self.objects, revision, self.legacy._load_manifest(revision))
        result = self.store.commit_assets(scope=scope, snapshot=verified, operation=operation, expected=request)
        if not result.created:
            self.read(scope=scope, design_id=design_id, revision_id=result.revision.design_revision_id)
        return result

    def derive_patch(
        self, *, scope: ResourceScope, design_id: str, base_revision_id: str,
        proposed: dict[str, str], operation: RevisionOperation, actor: str, now: datetime,
        expected_structure: tuple[int, str] | None = None,
    ) -> CommitResult:
        """基于冻结 identity2 派生，双草稿 head 不动；操作回执先于当前 head 校验。"""
        from pathlib import PurePosixPath

        from app.design.source_draft import SourceFile
        from app.models.enums import ArtifactKind

        self.drafts._actor(actor)
        self.drafts._design(scope, design_id, write=True)
        if operation.kind != "commit" or not operation.key.startswith("derived:"):
            raise InvalidRequestError("派生需要独立操作身份")
        prior = self.store.prior_operation(scope, design_id, operation)
        if prior is not None:
            self.read(scope=scope, design_id=design_id, revision_id=prior.design_revision_id)
            return CommitResult(prior, False)
        base = self.read(scope=scope, design_id=design_id, revision_id=base_revision_id)
        if not isinstance(base, AssetRevisionSnapshot):
            raise InvalidRequestError("资产派生必须使用 identity2 基准")
        files = {item.path: item for item in base.source.files}
        if not proposed or not set(proposed) <= set(files):
            raise InvalidRequestError("派生只能修改已有源码")
        for path, text in proposed.items():
            ref = self.objects.artifacts.put_bytes(
                run_id=design_namespace(design_id), name=f"patch_source_{uuid4().hex}",
                data=text.encode("utf-8"), kind=ArtifactKind.RTL, filename=PurePosixPath(path).name,
            )
            files[path] = SourceFile(path=path, role=files[path].role, artifact=ref,
                                     file_digest=ref.checksum, size_bytes=ref.size_bytes)
        # 保留旧 generation mapping，让 checksum 不一致显式呈现 divergence。
        source = SourceDraft.model_validate({
            **base.source.payload(), "base_revision_id": base_revision_id,
            "files": [files[item.path].model_dump(mode="json") for item in base.source.files],
        })
        graph = base.structure.payload()
        for block in graph["blocks"].values():
            external = block.get("external_source")
            if external is not None and external["path"] in proposed:
                external["checksum"] = files[external["path"]].file_digest
        structure = StructureDocument.model_validate(graph)
        design = self.store.get(scope=scope, design_id=design_id)
        if design is None:
            raise ResourceNotFoundError("设计不存在")
        if design.head_revision_id != base_revision_id:
            raise PreconditionFailedError("派生基准已被替换")
        identity = revision_identity(source, structure, design.design_key)
        prepared = self.objects.prepare(source)
        # version=0 表示 Revision 专属候选文档，不冒充任何用户草稿版本。
        source_ref = RevisionDraftRef(version=0, checksum=prepared.checksum,
                                      manifest=prepared.manifest, base_revision_id=base_revision_id)
        structure_ref = base.structure_ref
        if structure != base.structure:
            graph_ref = self.objects.prepare(structure)
            structure_ref = RevisionDraftRef(
                version=0, checksum=graph_ref.checksum, manifest=graph_ref.manifest,
                semantic_checksum=graph_ref.semantic_checksum, presence=graph_ref.presence,
            )
        revision_id = uuid4().hex
        message = operation.key
        manifest = {
            **build_manifest(identity, seq=design.head_seq + 1, parent_revision_id=base_revision_id,
                             files_by_path={item.path: item.artifact for item in source.files},
                             created_by=actor, created_at=now, message=message),
            "design_revision_id": revision_id, "restored_from": None,
            "drafts": {"source": source_ref.model_dump(mode="json"),
                       "structure": structure_ref.model_dump(mode="json")},
        }
        ref = self.objects.artifacts.put_json(
            run_id=design_namespace(design_id), name=f"revision_{revision_id}",
            payload=manifest, filename="revision.json",
        )
        revision = DesignRevisionRecord(
            design_revision_id=revision_id, scope=scope, design_id=design_id, seq=design.head_seq + 1,
            snapshot_hash=identity.snapshot_hash, files_digest=identity.files_digest,
            design_config_hash=identity.design_config_hash, manifest_ref=ref, entry_file=identity.entry_file,
            top_module=identity.top_module, verification_package=source.design_configuration.verification_package,
            file_count=len(source.files), total_bytes=sum(item.size_bytes for item in source.files),
            created_by=actor, created_at=now, parent_revision_id=base_revision_id, message=message,
            manifest_identity_required=True,
        )
        verified = read_asset_revision(self.objects, revision, self.legacy._load_manifest(revision))
        result = self.store.commit_assets(scope=scope, snapshot=verified, operation=operation, expected=None,
                                          expected_structure=expected_structure)
        self.read(scope=scope, design_id=design_id, revision_id=result.revision.design_revision_id)
        return result

    def read(self, *, scope: ResourceScope, design_id: str,
             revision_id: str) -> AssetRevisionSnapshot | RevisionSnapshot:
        self.drafts._design(scope, design_id)
        revision = self.store.get_revision(scope=scope, revision_id=revision_id)
        if revision is None or revision.design_id != design_id:
            raise ResourceNotFoundError("Revision 不属于当前设计")
        manifest = self.legacy._load_manifest(revision)
        if manifest.get("schema_version") == 2:
            return read_asset_revision(self.objects, revision, manifest)
        if manifest.get("schema_version") != 1:
            raise ArtifactIntegrityError("未知 Revision identity schema")
        return self.legacy.verify_revision_record(revision)

    def documents(self, snapshot: AssetRevisionSnapshot | RevisionSnapshot) -> tuple[SourceDraft, StructureDocument]:
        """投影已权威验证的快照；历史浏览不注入恢复操作的新 base_revision_id。"""
        if isinstance(snapshot, AssetRevisionSnapshot):
            source, structure = snapshot.source, snapshot.structure
        else:
            # 旧 identity1 未固定结构；禁止将当前图补入历史。
            body = snapshot.body.model_copy(update={"diagram": None})
            refs = {file["path"]: ArtifactRef.model_validate(file["artifact"]) for file in snapshot.manifest["files"]}
            source, structure = self.objects.convert_legacy(body, references=refs)
        return source, structure

    def restore_preview(self, *, scope: ResourceScope, design_id: str,
                        revision_id: str) -> tuple[SourceDraft, StructureDocument]:
        snapshot = self.read(scope=scope, design_id=design_id, revision_id=revision_id)
        source, structure = self.documents(snapshot)
        source = SourceDraft.model_validate({**source.payload(), "base_revision_id": revision_id})
        return source, structure

    def preview_restore(self, *, scope: ResourceScope, design_id: str, revision_id: str) -> DraftRestorePreview:
        source_state, _ = self.drafts.read(scope=scope, design_id=design_id, kind="source")
        structure_state, _ = self.drafts.read(scope=scope, design_id=design_id, kind="structure")
        source, structure = self.restore_preview(scope=scope, design_id=design_id, revision_id=revision_id)
        return DraftRestorePreview(source_state, structure_state, source, structure)

    def restore(self, *, scope: ResourceScope, design_id: str, revision_id: str,
                expected: DraftPreconditions, confirmation: bool, accept_legacy_absent: bool,
                actor: str, now: datetime, idempotency_key: str) -> tuple[AssetDraftState, AssetDraftState]:
        self.drafts._actor(actor)
        self.drafts._design(scope, design_id, write=True)
        expected = DraftPreconditions.model_validate(expected.model_dump(mode="json"))
        if confirmation is not True or not isinstance(accept_legacy_absent, bool):
            raise InvalidRequestError("恢复草稿必须显式确认")
        operation = IdeOperation.bind(
            scope_key=scope.scope_key, actor=actor, operation="restore_drafts", resource=design_id,
            key=idempotency_key, request={"revision_id": revision_id, **expected.model_dump(mode="json"),
                                          "confirmation": confirmation, "accept_legacy_absent": accept_legacy_absent},
        )
        prior = self.store.operations.read(operation)
        source, structure = self.restore_preview(scope=scope, design_id=design_id, revision_id=revision_id)
        if structure.presence == "legacy_absent" and accept_legacy_absent is not True:
            raise InvalidRequestError("旧 Revision 没有固定结构，必须确认清除当前结构")
        if prior is None:
            prepared_source, prepared_structure = self.objects.prepare(source), self.objects.prepare(structure)
            prior = self.store.restore_drafts(scope=scope, design_id=design_id, source=prepared_source,
                                               structure=prepared_structure, expected=expected, actor=actor, now=now,
                                               operation=operation)
        # 重放固定原结果版本，不回传后续 head；事务之外复验正式对象，不能降级到缓存。
        try:
            receipt = DraftRestoreReceipt.model_validate(prior)
            if (receipt.design_id != design_id or receipt.revision_id != revision_id
                    or receipt.source_version != expected.source_version + 1
                    or receipt.structure_version != expected.structure_version + 1):
                raise ValueError("恢复回执身份不一致")
            states = []
            for kind, document in (("source", source), ("structure", structure)):
                version, checksum = receipt.heads()[kind]
                state, restored = self.drafts.read(scope=scope, design_id=design_id, kind=kind, version=version)
                if state.prepared.checksum != checksum or restored != document:
                    raise ValueError("恢复回执与权威草稿不一致")
                states.append(state)
        except (ValueError, ResourceNotFoundError) as exc:
            raise ArtifactIntegrityError("恢复回执或结果版本校验失败") from exc
        return states[0], states[1]
