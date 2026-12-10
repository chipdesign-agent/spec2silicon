"""源码文件编辑与固定 Revision 导出；不从宿主路径读写工程文件。"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from pydantic import ValidationError

from app.design.asset_revision_service import AssetRevisionService
from app.design.asset_service import DraftAssetService
from app.design.asset_store import AssetDraftState
from app.design.revision_assets import AssetRevisionSnapshot
from app.design.source_draft import SourceDraft, SourceFile
from app.errors import InvalidRequestError, PreconditionFailedError, ResourceNotFoundError
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import SourceText, logical_path
from app.security.scope import ResourceScope

MAX_EXPORT_BYTES = 40 * 1024 * 1024


def file_path(value: str) -> str:
    try:
        return logical_path(value)
    except ValueError as exc:
        raise InvalidRequestError("文件逻辑路径不合法") from exc


def edited_source(source: SourceDraft, *, replacement: SourceFile | None, path: str,
                  rename_to: str | None = None) -> SourceDraft:
    """修改单文件后复验完整清单；不改变结构草稿或静默抹去生成分歧。"""
    path = file_path(path)
    existing = next((item for item in source.files if item.path == path), None)
    if replacement is None and existing is None:
        raise ResourceNotFoundError("文件不存在")
    if rename_to is not None:
        rename_to = file_path(rename_to)
        if rename_to == path or any(item.path.casefold() == rename_to.casefold() for item in source.files):
            raise InvalidRequestError("重命名目标已存在或与原路径相同")
        if any(item.path == path for item in source.generation):
            raise InvalidRequestError("生成文件重命名需要先显式解除生成映射")
    files = [replacement if item.path == path else item for item in source.files]
    if existing is None:
        files.append(replacement)
    files = [item for item in files if item is not None]
    entry = source.entry_file
    if entry == path:
        entry = rename_to if rename_to else (path if replacement is not None else None)
    if entry is None and files:
        if source.files:
            raise InvalidRequestError("删除入口文件前必须显式选择其他入口")
        entry = next((item.path for item in files if item.role == "source"), None)
    order = [rename_to if item == path and rename_to else item for item in source.compile_order]
    compiled = {item.path for item in files if item.role == "source"}
    order = [item for item in order if item in compiled]
    order.extend(item.path for item in files if item.role == "source" and item.path not in order)
    generation = [item for item in source.generation if item.path != path or replacement is not None]
    try:
        return SourceDraft.model_validate({
            **source.payload(), "files": [item.model_dump(mode="json") for item in files],
            "entry_file": entry, "compile_order": order,
            "include_dirs": source.include_dirs if files else (".",),
            "generation": [item.model_dump(mode="json") for item in generation],
        })
    except ValidationError as exc:
        raise InvalidRequestError("文件变更不满足源码清单约束") from exc


@dataclass(frozen=True)
class FileContent:
    path: str
    role: str
    text: str
    checksum: str
    size_bytes: int
    source_state: AssetDraftState | None
    revision_id: str | None = None


class AssetFileService:
    def __init__(self, revisions: AssetRevisionService) -> None:
        self.revisions = revisions
        self.drafts: DraftAssetService = revisions.drafts
        self.objects = revisions.objects

    def read(self, *, scope: ResourceScope, design_id: str, path: str,
             revision_id: str | None = None) -> FileContent:
        path = file_path(path)
        if revision_id is None:
            state, source = self.drafts.read(scope=scope, design_id=design_id, kind="source")
        else:
            snapshot = self.revisions.read(scope=scope, design_id=design_id, revision_id=revision_id)
            source, _ = self.revisions.documents(snapshot)
            state = None
        item = next((file for file in source.files if file.path == path), None)
        if item is None:
            raise ResourceNotFoundError("文件不属于所选草稿或 Revision")
        return FileContent(path, item.role, self.objects.read_ref(item.artifact).decode("utf-8"),
                           item.file_digest, item.size_bytes, state, revision_id)

    def _current(self, scope: ResourceScope, design_id: str, version: int, checksum: str, actor: str) -> SourceDraft:
        self.drafts._actor(actor)
        self.drafts._design(scope, design_id, write=True)
        state, source = self.drafts.read(scope=scope, design_id=design_id, kind="source")
        if (state.version, state.prepared.checksum) != (version, checksum):
            raise PreconditionFailedError("源码草稿已变化")
        return source

    def put(self, *, scope: ResourceScope, design_id: str, content: SourceText, expected_version: int,
            expected_checksum: str, actor: str, now: datetime) -> AssetDraftState:
        content = SourceText.model_validate(content.model_dump())
        source = self._current(scope, design_id, expected_version, expected_checksum, actor)
        ref = self.objects.artifacts.put_bytes(
            run_id=f"design-{design_id}", name=f"source_{text_digest(content.text)[7:]}",
            data=content.text.encode("utf-8"), kind=ArtifactKind.RTL, filename=PurePosixPath(content.path).name,
        )
        file = SourceFile(path=content.path, role=content.role, size_bytes=ref.size_bytes,
                          file_digest=ref.checksum, artifact=ref)
        document = edited_source(source, replacement=file, path=content.path)
        return self.drafts.save(scope=scope, document=document, expected_version=expected_version,
                                expected_checksum=expected_checksum, actor=actor, now=now)

    def remove(self, *, scope: ResourceScope, design_id: str, path: str, expected_version: int,
               expected_checksum: str, actor: str, now: datetime) -> AssetDraftState:
        source = self._current(scope, design_id, expected_version, expected_checksum, actor)
        document = edited_source(source, replacement=None, path=path)
        return self.drafts.save(scope=scope, document=document, expected_version=expected_version,
                                expected_checksum=expected_checksum, actor=actor, now=now)

    def rename(self, *, scope: ResourceScope, design_id: str, path: str, target: str, expected_version: int,
               expected_checksum: str, actor: str, now: datetime) -> AssetDraftState:
        path, target = file_path(path), file_path(target)
        source = self._current(scope, design_id, expected_version, expected_checksum, actor)
        old = next((file for file in source.files if file.path == path), None)
        if old is None:
            raise ResourceNotFoundError("文件不存在")
        try:
            replacement = SourceFile.model_validate({**old.model_dump(mode="json"), "path": target})
        except ValidationError as exc:
            raise InvalidRequestError("重命名后的扩展名与文件角色不符") from exc
        edited_source(source, replacement=replacement, path=path, rename_to=target)
        ref = self.objects.artifacts.put_bytes(
            run_id=f"design-{design_id}", name=f"source_{old.file_digest[7:]}",
            data=self.objects.read_ref(old.artifact), kind=ArtifactKind.RTL, filename=PurePosixPath(target).name,
        )
        replacement = SourceFile.model_validate({**replacement.model_dump(mode="json"), "artifact": ref})
        document = edited_source(source, replacement=replacement, path=path, rename_to=target)
        return self.drafts.save(scope=scope, document=document, expected_version=expected_version,
                                expected_checksum=expected_checksum, actor=actor, now=now)

    def export(self, *, scope: ResourceScope, design_id: str, revision_id: str) -> bytes:
        snapshot = self.revisions.read(scope=scope, design_id=design_id, revision_id=revision_id)
        source, structure = self.revisions.documents(snapshot)
        identity = (snapshot.identity.identity_payload() if isinstance(snapshot, AssetRevisionSnapshot)
                    else snapshot.body.to_identity(design_key=snapshot.manifest["design_key"]).identity_payload())
        # 传输清单仅含逻辑路径和摘要；不泄露存储 URI、bucket 或宿主路径。
        metadata = source.model_dump(mode="json", by_alias=True, exclude={"files", "assets", "generation"})
        metadata.update(revision_id=revision_id, snapshot_hash=snapshot.revision.snapshot_hash,
                        identity_schema=snapshot.manifest["schema_version"], identity=identity)
        refs = ([item.artifact for item in (*source.files, *source.assets)]
                + [item.mapping for item in source.generation])
        if sum(ref.size_bytes for ref in refs) > MAX_EXPORT_BYTES:
            raise InvalidRequestError("导出内容超过有界下载配额")
        entries = {f"files/{item.path}": self.objects.read_ref(item.artifact)
                   for item in (*source.files, *source.assets)}
        entries.update({f"generation/{i}.json": self.objects.read_ref(item.mapping)
                        for i, item in enumerate(source.generation)})
        metadata["files"] = [item.model_dump(mode="json", exclude={"artifact"}) for item in source.files]
        metadata["assets"] = [item.model_dump(mode="json", exclude={"artifact"}) for item in source.assets]
        metadata["generation"] = [{**item.model_dump(mode="json", exclude={"mapping"}),
                                   "mapping_path": f"generation/{i}.json", "mapping_checksum": item.mapping.checksum}
                                  for i, item in enumerate(source.generation)]
        entries["design.json"] = _json(metadata)
        entries["structure.json"] = _json(structure.payload())
        if sum(map(len, entries.values())) > MAX_EXPORT_BYTES:
            raise InvalidRequestError("导出内容超过有界下载配额")
        entries["checksums.json"] = _json({"schema": 1, "revision_id": revision_id, "files": {
            path: {"checksum": "sha256:" + hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}
            for path, data in entries.items()
        }})
        output = io.BytesIO()
        with ZipFile(output, "w", compression=ZIP_STORED) as archive:
            for path, data in sorted(entries.items()):
                member = ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
                member.external_attr = 0o100600 << 16
                archive.writestr(member, data)
        return output.getvalue()


def _json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
