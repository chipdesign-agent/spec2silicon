"""双草稿 Revision 的纯契约和权威对象校验；不修改旧身份解析。"""

from dataclasses import dataclass
from typing import Literal, Self

from pydantic import Field

from app.design.asset_store import AssetDraftState
from app.design.draft_assets import DraftArtifacts, DraftKind, PreparedDraft
from app.design.models import DesignModel, DesignRevisionRecord
from app.design.service import RevisionSnapshot, build_manifest
from app.design.source_draft import Digest, SourceDraft
from app.design.structure import StructureDocument
from app.errors import ArtifactIntegrityError
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot_v2 import DesignSnapshotIdentityV2


class DraftPreconditions(DesignModel):
    source_version: int = Field(ge=0, strict=True)
    source_checksum: Digest
    structure_version: int = Field(ge=0, strict=True)
    structure_checksum: Digest

    def heads(self) -> dict[DraftKind, tuple[int, str]]:
        return {"source": (self.source_version, self.source_checksum),
                "structure": (self.structure_version, self.structure_checksum)}


class AssetCommitRequest(DraftPreconditions):
    schema_version: Literal["design-commit@1"] = Field(default="design-commit@1", alias="schema")
    message: str = Field(default="", max_length=500)


class DraftRestoreReceipt(DraftPreconditions):
    schema_version: Literal[1] = 1
    design_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class RevisionDraftRef(DesignModel):
    version: int = Field(ge=0, strict=True)
    checksum: Digest
    manifest: ArtifactRef
    base_revision_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    semantic_checksum: Digest | None = None
    presence: Literal["present", "legacy_absent"] | None = None

    @classmethod
    def from_state(cls, state: AssetDraftState) -> Self:
        item = state.prepared
        return cls(version=state.version, checksum=item.checksum, manifest=item.manifest,
                   base_revision_id=item.base_revision_id, semantic_checksum=item.semantic_checksum,
                   presence=item.presence)

    def prepared(self, kind: DraftKind, design_id: str) -> PreparedDraft:
        if kind == "source" and (self.semantic_checksum is not None or self.presence is not None):
            raise ValueError("源码引用不能带结构属性")
        if kind == "structure" and (self.semantic_checksum is None or self.presence is None):
            raise ValueError("结构引用缺少摘要或历史状态")
        return PreparedDraft(kind, design_id, self.manifest, self.checksum, self.base_revision_id,
                             self.semantic_checksum, self.presence)


@dataclass(frozen=True)
class AssetRevisionSnapshot:
    revision: DesignRevisionRecord
    identity: DesignSnapshotIdentityV2
    source: SourceDraft
    structure: StructureDocument
    source_ref: RevisionDraftRef
    structure_ref: RevisionDraftRef
    manifest: dict


def execution_snapshot(objects: DraftArtifacts, snapshot: AssetRevisionSnapshot) -> RevisionSnapshot:
    """只投影 EDA 所需正文；manifest 和三哈希始终保留已验证的 identity2。"""
    from app.design.models import DesignDraftBody

    source = snapshot.source
    texts = {file.path: objects.read_ref(file.artifact).decode("utf-8") for file in source.files}
    by_path = {file.path: file for file in source.files}
    # schema 3 从文件顺序推导编译顺序，不能采用 schema 4 的存储排列。
    ordered = [by_path[path] for path in source.compile_order]
    ordered.extend(file for file in source.files if file.role != "source")
    payload = source.payload()
    for key in ("assets", "generation", "legacy_toolchain", "compile_order"):
        payload.pop(key)
    payload.update(schema=3, files=[{"path": file.path, "role": file.role, "text": texts[file.path]}
                                    for file in ordered], diagram=None, toolchain=None)
    return RevisionSnapshot(snapshot.revision, snapshot.manifest, DesignDraftBody.model_validate(payload), texts)


def revision_identity(source: SourceDraft, structure: StructureDocument, design_key: str) -> DesignSnapshotIdentityV2:
    source = SourceDraft.model_validate(source.payload())
    structure = StructureDocument.model_validate(structure.payload())
    if source.design_id != structure.design_id:
        raise ValueError("两个草稿不属于同一 Design")
    files = {file.path: file.file_digest for file in source.files}
    for block in structure.blocks.values():
        if (block.external_source is not None
                and files.get(block.external_source.path) != block.external_source.checksum):
            raise ValueError("External Block 来源必须与当前源码清单一致")
    payload = source.source_identity(design_key=design_key).identity_payload()
    return DesignSnapshotIdentityV2.model_validate({
        **payload, "schema_version": 2,
        "structure": {"presence": structure.presence, "semantic_checksum": structure.semantic_checksum,
                      "document_checksum": structure.document_checksum},
        "generation": [{**item.model_dump(mode="json", exclude={"mapping"}), "mapping_checksum": item.mapping.checksum}
                       for item in source.generation],
        "assets": [item.model_dump(mode="json", exclude={"artifact"}) for item in source.assets],
    })


def asset_manifest(identity: DesignSnapshotIdentityV2, source: SourceDraft, revision: DesignRevisionRecord,
                   source_ref: RevisionDraftRef, structure_ref: RevisionDraftRef) -> dict:
    return {
        **build_manifest(identity, seq=revision.seq, parent_revision_id=revision.parent_revision_id,
                         files_by_path={file.path: file.artifact for file in source.files},
                         created_by=revision.created_by, created_at=revision.created_at, message=revision.message),
        "design_revision_id": revision.design_revision_id, "restored_from": revision.restored_from,
        "drafts": {"source": source_ref.model_dump(mode="json"), "structure": structure_ref.model_dump(mode="json")},
    }


def read_asset_revision(objects: DraftArtifacts, revision: DesignRevisionRecord,
                        manifest: dict) -> AssetRevisionSnapshot:
    try:
        if revision.manifest_ref.run_id != f"design-{revision.design_id}":
            raise ValueError("Revision manifest 不属于当前 Design")
        if manifest["schema_version"] != 2:
            raise ValueError("不是已知 Revision identity2")
        source_ref = RevisionDraftRef.model_validate(manifest["drafts"]["source"])
        structure_ref = RevisionDraftRef.model_validate(manifest["drafts"]["structure"])
        source = objects.load(source_ref.prepared("source", revision.design_id))
        structure = objects.load(structure_ref.prepared("structure", revision.design_id))
        identity = revision_identity(source, structure, manifest["design_key"])
        expected = asset_manifest(identity, source, revision, source_ref, structure_ref)
        if expected != manifest:
            raise ValueError("Revision manifest 与双草稿权威对象不一致")
        if (revision.snapshot_hash != identity.snapshot_hash or revision.files_digest != identity.files_digest
                or revision.design_config_hash != identity.design_config_hash
                or revision.entry_file != identity.entry_file or revision.top_module != identity.top_module
                or revision.verification_package != source.design_configuration.verification_package
                or revision.file_count != len(source.files)
                or revision.total_bytes != sum(file.size_bytes for file in source.files)):
            raise ValueError("Revision 行与重算身份不一致")
    except (ValueError, KeyError, TypeError) as exc:
        raise ArtifactIntegrityError("Revision 双草稿或身份校验失败") from exc
    return AssetRevisionSnapshot(revision, identity, source, structure, source_ref, structure_ref, manifest)
