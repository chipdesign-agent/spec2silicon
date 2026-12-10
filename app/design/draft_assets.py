"""双草稿对象存储边界：所有字节上传和权威校验均先于数据库事务。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

from pydantic import ValidationError

from app.design.models import DesignDraftBody
from app.design.service import design_namespace
from app.design.source_draft import SourceDraft
from app.design.structure import StructureDocument
from app.errors import ArtifactIntegrityError
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.storage.artifact_store import ArtifactStore

DraftKind = Literal["source", "structure"]
DraftDocument = SourceDraft | StructureDocument


@dataclass(frozen=True)
class PreparedDraft:
    kind: DraftKind
    design_id: str
    manifest: ArtifactRef
    checksum: str
    base_revision_id: str | None = None
    semantic_checksum: str | None = None
    presence: str | None = None


class DraftArtifacts:
    def __init__(self, artifacts: ArtifactStore) -> None:
        self.artifacts = artifacts.authoritative_view()

    def convert_legacy(self, body: DesignDraftBody, *, references: Mapping[str, ArtifactRef] | None = None
                       ) -> tuple[SourceDraft, StructureDocument]:
        """只物化候选；不切换 authority、不改草稿版本或历史 Revision。"""
        body = DesignDraftBody.model_validate(body.payload())
        structure = StructureDocument.from_canvas(design_id=body.design_id, document=body.diagram)
        if references is not None and set(references) != {file.path for file in body.files}:
            raise ArtifactIntegrityError("旧 Revision 文件引用清单不完整")
        files = []
        for item in body.files:
            ref = references[item.path] if references is not None else self.artifacts.put_bytes(
                run_id=design_namespace(body.design_id), name=f"source_{text_digest(item.text)[7:]}",
                data=item.text.encode("utf-8"), kind=ArtifactKind.RTL, filename=PurePosixPath(item.path).name,
            )
            if ref.checksum != text_digest(item.text):
                raise ArtifactIntegrityError("上传源码摘要与原始字节不符")
            files.append({"path": item.path, "role": item.role, "artifact": ref.model_dump(mode="json"),
                          "size_bytes": ref.size_bytes, "file_digest": ref.checksum})
        payload = body.payload()
        payload.pop("diagram")
        payload["legacy_toolchain"] = payload.pop("toolchain")
        payload.update(schema=4, files=files, compile_order=list(body.compile_order))
        source = SourceDraft.model_validate(payload)
        return source, structure

    def prepare(self, document: DraftDocument) -> PreparedDraft:
        # 冻结模型中的 dict 仍可被调用方修改，所以在 IO 前完整重验而非信任 model_copy。
        if isinstance(document, SourceDraft):
            document = SourceDraft.model_validate(document.payload())
            kind: DraftKind = "source"
            self.verify_source(document)
            checksum = document.checksum
        else:
            document = StructureDocument.model_validate(document.payload())
            kind = "structure"
            checksum = document.document_checksum
        ref = self.artifacts.put_json(
            run_id=design_namespace(document.design_id), name=f"{kind}_draft_{checksum[7:]}",
            payload=document.payload(), kind=ArtifactKind.REPORT, filename=f"{kind}.json",
        )
        prepared = PreparedDraft(
            kind=kind, design_id=document.design_id, manifest=ref, checksum=checksum,
            base_revision_id=document.base_revision_id if isinstance(document, SourceDraft) else None,
            semantic_checksum=document.semantic_checksum if isinstance(document, StructureDocument) else None,
            presence=document.presence if isinstance(document, StructureDocument) else None,
        )
        self.load(prepared)
        return prepared

    def load(self, prepared: PreparedDraft) -> DraftDocument:
        if prepared.manifest.run_id != design_namespace(prepared.design_id):
            raise ArtifactIntegrityError("草稿清单不属于当前 Design")
        model = SourceDraft if prepared.kind == "source" else StructureDocument
        try:
            document = model.model_validate_json(self.read_ref(prepared.manifest))
        except (ValidationError, ValueError) as exc:
            raise ArtifactIntegrityError("草稿清单不符合已知 schema") from exc
        actual = document.checksum if isinstance(document, SourceDraft) else document.document_checksum
        if document.design_id != prepared.design_id or actual != prepared.checksum:
            raise ArtifactIntegrityError("草稿清单与版本记录不匹配")
        if isinstance(document, SourceDraft):
            if document.base_revision_id != prepared.base_revision_id:
                raise ArtifactIntegrityError("源码草稿 base revision 不一致")
            self.verify_source(document)
        elif document.semantic_checksum != prepared.semantic_checksum or document.presence != prepared.presence:
            raise ArtifactIntegrityError("结构语义摘要或历史存在性不一致")
        return document

    def read_ref(self, ref: ArtifactRef) -> bytes:
        data = self.artifacts.read_bytes(ref)
        if len(data) != ref.size_bytes:
            raise ArtifactIntegrityError("ArtifactRef 大小与权威字节不一致")
        return data

    def verify_source(self, document: SourceDraft) -> None:
        for file in document.files:
            try:
                self.read_ref(file.artifact).decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ArtifactIntegrityError("源码不是合法 UTF-8") from exc
        for binding in document.generation:
            self.read_ref(binding.mapping)
        for asset in document.assets:
            self.read_ref(asset.artifact)
