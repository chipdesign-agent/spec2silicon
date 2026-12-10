"""ZIP 归档导入预检与确认应用；所有安全检查在服务端复验，不信任预检响应。

预检上传归档对象并登记会话（稳定投影 + 摘要）；确认应用时重新解析归档、
复验预检摘要，再按内容寻址上传源码并经双 CAS 保存草稿。预检响应中的冲突
与警告按当前草稿动态计算，不入库、不参与摘要；拒绝 Zip Slip、符号链接、
加密成员、路径大小写碰撞、解压炸弹和超额内容。
"""

from __future__ import annotations

import io
import json
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from pydantic import ValidationError

from app.design.asset_files import file_path
from app.design.asset_service import DraftAssetService
from app.design.asset_store import AssetDraftState
from app.design.service import design_namespace
from app.design.source_draft import SourceDraft, SourceFile
from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    PreconditionFailedError,
    ResourceNotFoundError,
)
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import MAX_BUNDLE_FILES, MAX_SOURCE_BYTES, logical_path, text_bundle_digest
from app.persistence.ide_operations import IdeOperation, IdeOperationStore
from app.security.scope import ResourceScope
from app.storage.artifact_store import sha256_of

MAX_IMPORT_ARCHIVE_BYTES = 40 * 1024 * 1024
MAX_IMPORT_ENTRIES = 512
MAX_IMPORT_TOTAL_BYTES = MAX_BUNDLE_FILES * MAX_SOURCE_BYTES
_ROLES = {".sv": "source", ".v": "source", ".svh": "header", ".vh": "header"}


@dataclass(frozen=True)
class PlannedFile:
    path: str
    role: str
    text: str
    checksum: str
    size_bytes: int


@dataclass(frozen=True)
class ImportPlan:
    archive_checksum: str
    archive_size: int
    files: tuple[PlannedFile, ...]
    entry_suggestion: str | None
    total_bytes: int

    def projection(self) -> dict[str, object]:
        """入库的稳定投影；不含正文与动态冲突标记，apply 重解析后可整体复验。"""
        return {
            "schema": 1,
            "zip_checksum": self.archive_checksum,
            "zip_size": self.archive_size,
            "entry_suggestion": self.entry_suggestion,
            "total_bytes": self.total_bytes,
            "files": [{"path": item.path, "role": item.role, "size_bytes": item.size_bytes,
                       "checksum": item.checksum} for item in self.files],
        }


@dataclass(frozen=True)
class ImportSession:
    design_id: str
    import_id: str
    plan: ImportPlan
    preview_checksum: str
    conflicts: tuple[str, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class ImportApplyResult:
    applied: tuple[str, ...]
    source_version: int
    source_checksum: str


def parse_archive(data: bytes) -> ImportPlan:
    """把 ZIP 归档解析为导入计划；上限内流式读取成员，不做无界解压。"""
    if not data:
        raise InvalidRequestError("导入归档为空")
    if len(data) > MAX_IMPORT_ARCHIVE_BYTES:
        raise InvalidRequestError("导入归档超过 40 MiB 上限")
    archive_checksum = sha256_of(data)
    planned: dict[str, PlannedFile] = {}
    folded: dict[str, str] = {}
    total = 0
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_IMPORT_ENTRIES:
                raise InvalidRequestError("归档条目数超过 512 上限")
            for info in infos:
                if info.is_dir():
                    continue
                _reject_member(info)
                path = _member_path(info)
                role = _member_role(path)
                text, size = _read_member(archive, info)
                previous = folded.setdefault(path.casefold(), path)
                if previous != path:
                    raise InvalidRequestError(f"归档内路径大小写碰撞：{previous} 与 {path}")
                total += size
                if total > MAX_IMPORT_TOTAL_BYTES:
                    raise InvalidRequestError("解压总内容超过 32 MiB 配额")
                planned[path] = PlannedFile(path=path, role=role, text=text,
                                            checksum=text_digest(text), size_bytes=size)
    except InvalidRequestError:
        raise
    except (BadZipFile, OSError, ValueError, RuntimeError) as exc:
        raise InvalidRequestError("归档不是可读取的 ZIP 文件") from exc
    if not planned:
        raise InvalidRequestError("归档没有可导入的 RTL 文件")
    if len(planned) > MAX_BUNDLE_FILES:
        raise InvalidRequestError(f"可导入文件超过 {MAX_BUNDLE_FILES} 个上限")
    sources = [item.path for item in planned.values() if item.role == "source"]
    return ImportPlan(
        archive_checksum=archive_checksum, archive_size=len(data),
        files=tuple(planned[path] for path in sorted(planned)),
        entry_suggestion=sources[0] if len(sources) == 1 else None,
        total_bytes=total,
    )


def _reject_member(info: ZipInfo) -> None:
    if info.flag_bits & 0x1:
        raise InvalidRequestError("不接受加密归档成员")
    if info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
        raise InvalidRequestError("归档成员压缩格式不受支持")
    fmt = stat.S_IFMT(info.external_attr >> 16)
    if fmt not in (0, stat.S_IFREG):
        raise InvalidRequestError("不接受符号链接或特殊文件成员")


def _member_path(info: ZipInfo) -> str:
    try:
        return logical_path(info.filename)
    except ValueError as exc:
        raise InvalidRequestError(f"归档成员路径不安全：{info.filename}") from exc


def _member_role(path: str) -> str:
    role = _ROLES.get(PurePosixPath(path).suffix)
    if role is None:
        raise InvalidRequestError("只接受 .sv/.v 源文件与 .svh/.vh 头文件")
    return role


def _read_member(archive: ZipFile, info: ZipInfo) -> tuple[str, int]:
    if info.file_size <= 0 or info.file_size > MAX_SOURCE_BYTES:
        raise InvalidRequestError("单个 RTL 文件必须非空且不超过 1 MiB")
    with archive.open(info) as member:
        raw = member.read(MAX_SOURCE_BYTES + 1)
    if len(raw) != info.file_size:
        raise InvalidRequestError("归档成员大小与目录声明不一致")
    try:
        return raw.decode("utf-8"), len(raw)
    except UnicodeDecodeError as exc:
        raise InvalidRequestError("源文件不是合法 UTF-8") from exc


def _conflicts(plan: ImportPlan, source: SourceDraft) -> tuple[str, ...]:
    folded = {file.path.casefold(): file.path for file in source.files}
    return tuple(sorted(folded[item.path.casefold()] for item in plan.files
                        if item.path.casefold() in folded))


def _warnings(plan: ImportPlan, source: SourceDraft) -> tuple[str, ...]:
    conflicts = _conflicts(plan, source)
    generated = {binding.path.casefold() for binding in source.generation}
    warnings: list[str] = []
    if conflicts:
        warnings.append("存在同名冲突，应用默认拒绝覆盖；需要显式 overwrite=true")
        if any(path.casefold() in generated for path in conflicts):
            warnings.append("冲突包含生成映射文件，覆盖会被拒绝")
    if plan.entry_suggestion is None:
        warnings.append("归档含多个源文件，若原入口失效需在应用时显式提供 entry_file")
    return tuple(warnings)


def _merge_files(source: SourceDraft, parsed: ImportPlan, *, entry_file: str | None, overwrite: bool,
                 upload: Callable[[PlannedFile], SourceFile]) -> SourceDraft:
    """导入合并只新增或整体替换文件；生成映射文件不可被导入覆盖。"""
    existing = {file.path: file for file in source.files}
    folded = {path.casefold(): path for path in existing}
    conflicts = sorted({folded[item.path.casefold()] for item in parsed.files
                        if item.path.casefold() in folded})
    if conflicts:
        if not overwrite:
            raise ConflictError("导入与现有文件同名冲突：" + ", ".join(conflicts))
        generated = {binding.path.casefold() for binding in source.generation}
        protected = [path for path in conflicts if path.casefold() in generated]
        if protected:
            raise InvalidRequestError("生成映射文件不能通过导入覆盖：" + ", ".join(protected))
    if len({*(file.path for file in source.files if file.path not in conflicts),
            *(item.path for item in parsed.files)}) > MAX_BUNDLE_FILES:
        raise InvalidRequestError(f"合并后文件数超过 {MAX_BUNDLE_FILES} 个上限")
    uploaded: dict[str, SourceFile] = {}
    drop: set[str] = set()
    for item in parsed.files:
        target = folded.get(item.path.casefold())
        if target is None:
            uploaded[item.path] = upload(item)
        elif target != item.path:
            # 大小写不同的同名冲突：移除现有条目，按归档路径新增。
            drop.add(target)
            uploaded[item.path] = upload(item)
        else:
            uploaded[item.path] = upload(item)
    files = [uploaded.pop(file.path) if file.path in uploaded and file.path not in drop
             else file for file in source.files if file.path not in drop]
    files.extend(uploaded[path] for path in sorted(uploaded))
    sources = {file.path for file in files if file.role == "source"}
    if entry_file is not None:
        entry = file_path(entry_file)
        if entry not in sources:
            raise InvalidRequestError("entry_file 必须属于导入后的 source 文件清单")
    elif source.entry_file in sources:
        entry = source.entry_file
    elif len(sources) == 1:
        entry = next(iter(sources))
    else:
        raise InvalidRequestError("导入后存在多个源文件且原入口失效，需要显式提供 entry_file")
    order = [path for path in source.compile_order if path in sources]
    order.extend(sorted(path for path in sources if path not in order))
    try:
        return SourceDraft.model_validate({
            **source.payload(), "files": [item.model_dump(mode="json") for item in files],
            "entry_file": entry, "compile_order": order, "include_dirs": source.include_dirs,
        })
    except ValidationError as exc:
        raise InvalidRequestError("导入后的源码清单不满足约束") from exc


def _result_from_receipt(receipt: dict[str, object]) -> ImportApplyResult:
    try:
        if receipt.get("schema") != 1:
            raise ValueError("未知导入回执 schema")
        applied = receipt["applied"]
        if not isinstance(applied, list):
            raise ValueError("回执 applied 必须是路径列表")
        return ImportApplyResult(
            applied=tuple(str(path) for path in applied),
            source_version=int(receipt["source_version"]),
            source_checksum=str(receipt["source_checksum"]),
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise ArtifactIntegrityError("导入回执完整性校验失败") from exc


class AssetImportService:
    """ZIP 导入预检与应用；幂等回执只保存有界身份与版本摘要。"""

    def __init__(self, drafts: DraftAssetService) -> None:
        self.drafts = drafts
        self.objects = drafts.documents
        self.database = drafts.store.database
        self._operations = IdeOperationStore(self.database)

    def preview(self, *, scope: ResourceScope, design_id: str, data: bytes, actor: str,
                now: datetime) -> ImportSession:
        """上传归档并登记会话；不改草稿，重复提交产生新会话。"""
        self.drafts._actor(actor)
        self.drafts._design(scope, design_id, write=True)
        _, source = self._current_source(scope, design_id)
        plan = parse_archive(data)
        ref = self.objects.artifacts.put_bytes(
            run_id=design_namespace(design_id), name=f"import_{plan.archive_checksum[7:]}",
            data=data, kind=ArtifactKind.ARCHIVE, media_type="application/zip", filename="import.zip",
        )
        if ref.checksum != plan.archive_checksum or ref.size_bytes != plan.archive_size:
            raise ArtifactIntegrityError("归档上传摘要与原始字节不符")
        import_id = uuid4().hex
        projection = plan.projection()
        checksum = text_bundle_digest(projection)
        self._insert_session(scope, design_id, import_id, ref, projection, checksum, actor, now)
        return ImportSession(design_id=design_id, import_id=import_id, plan=plan, preview_checksum=checksum,
                             conflicts=_conflicts(plan, source), warnings=_warnings(plan, source))

    def get(self, *, scope: ResourceScope, design_id: str, import_id: str) -> ImportSession:
        """读取会话并复验预检摘要；conflicts/warnings 按当前草稿重新计算。"""
        self.drafts._design(scope, design_id)
        row = self._session(scope, design_id, import_id)
        plan = self._plan_from_row(row)
        _, source = self._current_source(scope, design_id)
        return ImportSession(design_id=design_id, import_id=import_id, plan=plan,
                             preview_checksum=str(row["preview_checksum"]),
                             conflicts=_conflicts(plan, source), warnings=_warnings(plan, source))

    def apply(self, *, scope: ResourceScope, design_id: str, import_id: str, entry_file: str | None,
              overwrite: bool, expected_version: int, expected_checksum: str, actor: str, now: datetime,
              idempotency_key: str) -> ImportApplyResult:
        """按会话重新解析归档并合并草稿；幂等回执在保存成功后独立事务登记。"""
        self.drafts._actor(actor)
        self.drafts._design(scope, design_id, write=True)
        row = self._session(scope, design_id, import_id)
        self._plan_from_row(row)
        operation = IdeOperation.bind(
            scope_key=scope.scope_key, actor=actor, operation="apply_import",
            resource=f"designs/{design_id}/imports/{import_id}", key=idempotency_key,
            request={"import_id": import_id, "entry_file": entry_file, "overwrite": overwrite,
                     "expected_version": expected_version, "expected_checksum": expected_checksum},
        )
        replay = self._operations.read(operation)
        if replay is not None:
            return _result_from_receipt(replay)
        state, source = self._current_source(scope, design_id)
        if (state.version, state.prepared.checksum) != (expected_version, expected_checksum):
            raise PreconditionFailedError("源码草稿已变化")
        zip_ref = ArtifactRef.model_validate_json(str(row["zip_ref_json"]))
        if zip_ref.run_id != design_namespace(design_id) or zip_ref.kind is not ArtifactKind.ARCHIVE:
            raise ArtifactIntegrityError("导入归档引用不属于当前设计")
        parsed = parse_archive(self.objects.read_ref(zip_ref))
        if text_bundle_digest(parsed.projection()) != str(row["preview_checksum"]):
            raise ArtifactIntegrityError("归档内容与会话预检摘要不一致")
        document = _merge_files(source, parsed, entry_file=entry_file, overwrite=overwrite,
                                upload=lambda item: self._upload(design_id, item))
        saved = self.drafts.save(scope=scope, document=document, expected_version=expected_version,
                                 expected_checksum=expected_checksum, actor=actor, now=now)
        applied = tuple(item.path for item in parsed.files)
        receipt = {"schema": 1, "import_id": import_id, "design_id": design_id, "applied": list(applied),
                   "source_version": saved.version, "source_checksum": saved.prepared.checksum}
        with self.database.connection() as conn:
            self._operations.insert(conn, operation, receipt, now)
        return ImportApplyResult(applied=applied, source_version=saved.version,
                                 source_checksum=saved.prepared.checksum)

    def _current_source(self, scope: ResourceScope, design_id: str) -> tuple[AssetDraftState, SourceDraft]:
        try:
            state, document = self.drafts.read(scope=scope, design_id=design_id, kind="source")
        except ResourceNotFoundError as exc:
            raise ConflictError("设计尚未切换独立草稿 authority，无法导入") from exc
        if not isinstance(document, SourceDraft):
            raise ArtifactIntegrityError("源码草稿类型异常")
        return state, document

    def _upload(self, design_id: str, item: PlannedFile) -> SourceFile:
        ref = self.objects.artifacts.put_bytes(
            run_id=design_namespace(design_id), name=f"source_{item.checksum[7:]}",
            data=item.text.encode("utf-8"), kind=ArtifactKind.RTL, filename=PurePosixPath(item.path).name,
        )
        if ref.checksum != item.checksum or ref.size_bytes != item.size_bytes:
            raise ArtifactIntegrityError("导入源码摘要与原始字节不符")
        return SourceFile(path=item.path, role=item.role, size_bytes=ref.size_bytes,
                          file_digest=ref.checksum, artifact=ref)

    def _insert_session(self, scope: ResourceScope, design_id: str, import_id: str, ref: ArtifactRef,
                        projection: dict[str, object], checksum: str, actor: str, now: datetime) -> None:
        with self.database.transaction() as conn:
            self.database.execute(
                conn, "INSERT INTO platform_design_import_sessions "
                "(scope_key,design_id,import_id,zip_ref_json,preview_json,preview_checksum,created_by,created_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (scope.scope_key, design_id, import_id, ref.model_dump_json(),
                 json.dumps(projection, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                 checksum, actor, now.replace(tzinfo=None)),
            )

    def _session(self, scope: ResourceScope, design_id: str, import_id: str) -> dict[str, object]:
        with self.database.connection() as conn:
            row = self.database.fetch_one(
                conn, "SELECT zip_ref_json,preview_json,preview_checksum FROM platform_design_import_sessions "
                "WHERE scope_key=%s AND design_id=%s AND import_id=%s",
                (scope.scope_key, design_id, import_id),
            )
        if row is None:
            raise ResourceNotFoundError("导入会话不存在")
        return row

    def _plan_from_row(self, row: dict[str, object]) -> ImportPlan:
        try:
            projection = json.loads(str(row["preview_json"]))
            if projection.get("schema") != 1 or text_bundle_digest(projection) != row["preview_checksum"]:
                raise ValueError("预检摘要不匹配")
            files = tuple(PlannedFile(path=str(item["path"]), role=str(item["role"]), text="",
                                      checksum=str(item["checksum"]), size_bytes=int(item["size_bytes"]))
                          for item in projection["files"])
            if not 1 <= len(files) <= MAX_BUNDLE_FILES:
                raise ValueError("预检文件数越界")
            if any(item.role not in ("source", "header") for item in files):
                raise ValueError("预检文件角色非法")
            suggestion = projection["entry_suggestion"]
            if suggestion is not None and not isinstance(suggestion, str):
                raise ValueError("入口建议类型非法")
            return ImportPlan(archive_checksum=str(projection["zip_checksum"]),
                              archive_size=int(projection["zip_size"]), files=files,
                              entry_suggestion=suggestion, total_bytes=int(projection["total_bytes"]))
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ArtifactIntegrityError("导入预检记录完整性校验失败") from exc
