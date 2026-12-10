"""固定 Revision 的源码、结构和配置差异；不使用 Run 或验证结论。"""

from __future__ import annotations

import difflib
from typing import Literal

from pydantic import Field, JsonValue

from app.design.asset_revision_service import AssetRevisionService
from app.design.models import DesignModel
from app.design.source_draft import Digest, SourceDraft, SourceFile
from app.design.structure import StructureDocument
from app.models.design_diff import DIFF_CONTEXT_LINES, MAX_FILE_DIFF_BYTES, MAX_TOTAL_DIFF_BYTES
from app.models.rtl_bundle import text_bundle_digest
from app.security.scope import ResourceScope

MAX_DIFF_LINES = 10_000
MAX_LINE_PAIRS = 4_000_000


class FieldDelta(DesignModel):
    path: str
    before_exists: bool
    after_exists: bool
    before: JsonValue = None
    after: JsonValue = None


def field_deltas(before: dict, after: dict, prefix: str = "") -> tuple[FieldDelta, ...]:
    """JSON Pointer 路径；缺失与显式 null 分开，数组顺序也是配置内容。"""
    result = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        path = prefix + "/" + key.replace("~", "~0").replace("/", "~1")
        if key in before and key in after and old == new:
            continue
        if isinstance(old, dict) and isinstance(new, dict):
            result.extend(field_deltas(old, new, path))
        else:
            result.append(FieldDelta(path=path, before_exists=key in before, after_exists=key in after,
                                     before=old, after=new))
    return tuple(result)


class SourceChange(DesignModel):
    path: str
    change: Literal["added", "removed", "modified"]
    before: dict[str, JsonValue] | None = None
    after: dict[str, JsonValue] | None = None
    text_changed: bool
    hunks: tuple[str, ...] = ()
    omitted_reason: Literal["binary", "comparison_budget", "output_budget"] | None = None


class ObjectDelta(DesignModel):
    id: str
    change: Literal["added", "removed", "modified"]
    fields: tuple[FieldDelta, ...]


class StructureDelta(DesignModel):
    before_presence: Literal["present", "legacy_absent"]
    after_presence: Literal["present", "legacy_absent"]
    semantic_changed: bool
    document_changed: bool
    blocks: tuple[ObjectDelta, ...]
    nets: tuple[ObjectDelta, ...]
    document_fields: tuple[FieldDelta, ...]


def structure_delta(before: StructureDocument, after: StructureDocument) -> StructureDelta:
    def objects(old: dict, new: dict) -> tuple[ObjectDelta, ...]:
        result = []
        for key in sorted(old.keys() | new.keys()):
            fields = field_deltas(old[key].model_dump(mode="json", by_alias=True) if key in old else {},
                                  new[key].model_dump(mode="json", by_alias=True) if key in new else {})
            if fields:
                result.append(ObjectDelta(id=key, change="added" if key not in old else (
                    "removed" if key not in new else "modified"), fields=fields))
        return tuple(result)

    def metadata(document: StructureDocument) -> dict:
        return document.model_dump(mode="json", by_alias=True,
                                   exclude={"blocks", "nets", "design_id", "schema_version"})

    return StructureDelta(
        before_presence=before.presence, after_presence=after.presence,
        semantic_changed=before.semantic_checksum != after.semantic_checksum,
        document_changed=before.document_checksum != after.document_checksum,
        blocks=objects(before.blocks, after.blocks), nets=objects(before.nets, after.nets),
        document_fields=field_deltas(metadata(before), metadata(after)),
    )


def text_hunks(before: str, after: str, budget: int) -> tuple[tuple[str, ...], str | None]:
    if "\x00" in before or "\x00" in after:
        return (), "binary"
    if budget <= 0:
        return (), "output_budget"
    # 有界输入和比较规模，避免对大量相似行做无界二次复杂度的 SequenceMatcher。
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    if max(len(old), len(new)) > MAX_DIFF_LINES or len(old) * len(new) > MAX_LINE_PAIRS:
        return (), "comparison_budget"
    lines: list[str] = []
    used = 0
    for line in difflib.unified_diff(old, new, fromfile="before", tofile="after", n=DIFF_CONTEXT_LINES):
        used += len(line.encode("utf-8"))
        if used > budget:
            return (), "output_budget"
        lines.append(line)
    return tuple(lines), None


def source_configuration(source: SourceDraft) -> dict:
    return source.model_dump(mode="json", by_alias=True, exclude={
        "schema_version", "design_id", "base_revision_id", "files", "assets", "generation",
    })


class DiffSide(DesignModel):
    revision_id: str
    identity_schema: Literal[1, 2]
    snapshot_hash: Digest


class AssetRevisionDiff(DesignModel):
    schema_version: Literal["design-revision-diff@2"] = Field(default="design-revision-diff@2", alias="schema")
    design_id: str
    before: DiffSide
    after: DiffSide
    identical: bool
    files: tuple[SourceChange, ...]
    structure: StructureDelta
    configuration: tuple[FieldDelta, ...]
    assets: tuple[FieldDelta, ...]
    generation: tuple[FieldDelta, ...]
    checksum: Digest


class AssetDiffService:
    def __init__(self, revisions: AssetRevisionService) -> None:
        self.revisions = revisions

    def compare(self, *, scope: ResourceScope, design_id: str, before: str, after: str) -> AssetRevisionDiff:
        # 两侧都重新授权归属并权威读；即使 hash 相同也不能跳过对象完整性验证。
        old = self.revisions.read(scope=scope, design_id=design_id, revision_id=before)
        new = self.revisions.read(scope=scope, design_id=design_id, revision_id=after)
        left, left_graph = self.revisions.documents(old)
        right, right_graph = self.revisions.documents(new)
        old_files, new_files = ({item.path: item for item in doc.files} for doc in (left, right))
        changes = []
        remaining = MAX_TOTAL_DIFF_BYTES
        for path in sorted(old_files.keys() | new_files.keys()):
            a, b = old_files.get(path), new_files.get(path)
            meta_a, meta_b = self._file_metadata(a), self._file_metadata(b)
            if meta_a == meta_b:
                continue
            text_changed = a is None or b is None or a.file_digest != b.file_digest
            hunks, reason = (), None
            if text_changed:
                hunks, reason = text_hunks(
                    self.revisions.objects.read_ref(a.artifact).decode("utf-8") if a else "",
                    self.revisions.objects.read_ref(b.artifact).decode("utf-8") if b else "",
                    min(MAX_FILE_DIFF_BYTES, remaining),
                )
                remaining -= sum(len(line.encode("utf-8")) for line in hunks)
            changes.append(SourceChange(path=path, change="added" if a is None else (
                "removed" if b is None else "modified"), before=meta_a, after=meta_b, text_changed=text_changed,
                hunks=hunks, omitted_reason=reason))

        def side(snapshot) -> dict:
            return {"revision_id": snapshot.revision.design_revision_id,
                    "identity_schema": snapshot.manifest["schema_version"],
                    "snapshot_hash": snapshot.revision.snapshot_hash}

        def assets(source: SourceDraft) -> dict:
            return {item.path: item.model_dump(mode="json", exclude={"artifact"}) for item in source.assets}

        def generation(source: SourceDraft) -> dict:
            return {item.path: {**item.model_dump(mode="json", exclude={"mapping"}),
                                "mapping_checksum": item.mapping.checksum} for item in source.generation}

        payload = {
            "schema": "design-revision-diff@2", "design_id": design_id, "before": side(old), "after": side(new),
            "identical": old.revision.snapshot_hash == new.revision.snapshot_hash,
            "files": [item.model_dump(mode="json") for item in changes],
            "structure": structure_delta(left_graph, right_graph).model_dump(mode="json"),
            "configuration": [item.model_dump(mode="json") for item in field_deltas(
                source_configuration(left), source_configuration(right))],
            "assets": [item.model_dump(mode="json") for item in field_deltas(assets(left), assets(right))],
            "generation": [item.model_dump(mode="json") for item in field_deltas(generation(left), generation(right))],
        }
        payload["identical"] = payload["identical"] and not any((
            payload["files"], payload["structure"]["document_changed"], payload["configuration"],
            payload["assets"], payload["generation"],
        ))
        return AssetRevisionDiff.model_validate({**payload, "checksum": text_bundle_digest(payload)})

    @staticmethod
    def _file_metadata(file: SourceFile | None) -> dict | None:
        return file.model_dump(mode="json", exclude={"artifact"}) if file else None
