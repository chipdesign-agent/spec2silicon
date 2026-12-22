"""结构图 → RTL 候选生成：预览固定输入版本，确认应用走双 CAS 与幂等回执。

生成只产出候选文件与生成映射 artifact，不写草稿、不建 Revision、不产生任何
PASS；预览会话固定双草稿版本与结构语义摘要，应用时复验会话一致性并检测
divergence，禁止静默覆盖人工修改。LLM 未配置时抛 LLMUnavailableError，
不伪造 RTL；External Block、层级与 inout 端口无法进入单文件生成器，显式拒绝。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import PurePosixPath
from uuid import uuid4

from pydantic import ValidationError

from app.agent.llm import StructuredLLM
from app.agent.llm_factory import LLMSelection
from app.design.asset_files import file_path
from app.design.asset_service import DraftAssetService
from app.design.asset_store import AssetDraftState
from app.design.diagram_rtl import (
    MAX_BLOCKS,
    MAX_NETS,
    MAX_PORTS_PER_BLOCK,
    CandidateFile,
    DiagramGenerateRequest,
    DiagramGenerateView,
    generate_diagram_rtl,
    lint_diagram,
)
from app.design.service import design_namespace
from app.design.source_draft import GenerationBinding, SourceDraft, SourceFile
from app.design.structure import StructureDocument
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
from app.models.rtl_bundle import MAX_BUNDLE_FILES, MAX_SOURCE_BYTES, text_bundle_digest
from app.persistence.ide_operations import IdeOperation, IdeOperationStore
from app.runtime.workspace import repository_root
from app.security.scope import ResourceScope
from app.storage.artifact_store import sha256_of

GENERATOR_VERSION = "diagram-rtl@1"
#: validate 端点的占位需求文本；只用于通过请求校验，不会进入任何 LLM 调用。
_VALIDATE_REQUIREMENT = "validate-only：结构静态检查，不进入生成。"


@dataclass(frozen=True)
class GenerationFileSpec:
    path: str
    role: str
    checksum: str
    size_bytes: int
    file_ref: ArtifactRef | None = None
    mapping_ref: ArtifactRef | None = None


@dataclass(frozen=True)
class GenerationPlan:
    generator_version: str
    structure_version: int
    structure_checksum: str
    structure_semantic_checksum: str
    source_version: int
    source_checksum: str
    entry_suggestion: str | None
    total_bytes: int
    checks: tuple[str, ...]
    warnings: tuple[str, ...]
    provenance: str
    model: str | None
    mode: str
    spec_source: str
    spec_digest: str | None
    attempts: int
    files: tuple[GenerationFileSpec, ...]

    def projection(self) -> dict[str, object]:
        """入库的稳定投影；不含候选正文，应用与读取从内容寻址对象复验后重建。"""
        return {
            "schema": 1,
            "generator_version": self.generator_version,
            "structure_version": self.structure_version,
            "structure_checksum": self.structure_checksum,
            "structure_semantic_checksum": self.structure_semantic_checksum,
            "source_version": self.source_version,
            "source_checksum": self.source_checksum,
            "entry_suggestion": self.entry_suggestion,
            "total_bytes": self.total_bytes,
            "checks": list(self.checks),
            "warnings": list(self.warnings),
            "provenance": self.provenance,
            "model": self.model,
            "mode": self.mode,
            "spec_source": self.spec_source,
            "spec_digest": self.spec_digest,
            "attempts": self.attempts,
            "files": [{"path": item.path, "role": item.role, "size_bytes": item.size_bytes,
                       "checksum": item.checksum,
                       "file_ref": None if item.file_ref is None else item.file_ref.model_dump(mode="json"),
                       "mapping_ref": None if item.mapping_ref is None else item.mapping_ref.model_dump(mode="json")}
                      for item in self.files],
        }


@dataclass(frozen=True)
class GenerationFile:
    path: str
    role: str
    text: str
    checksum: str
    size_bytes: int
    file_ref: ArtifactRef
    mapping_ref: ArtifactRef


@dataclass(frozen=True)
class GenerationSession:
    design_id: str
    generation_id: str
    plan: GenerationPlan
    preview_checksum: str
    files: tuple[GenerationFile, ...]
    conflicts: tuple[str, ...]
    warnings: tuple[str, ...]
    replayed: bool = False


@dataclass(frozen=True)
class GenerationApplyResult:
    applied: tuple[str, ...]
    replaced: tuple[str, ...]
    divergent: tuple[str, ...]
    source_version: int
    source_checksum: str


def structure_to_request(document: StructureDocument, *, design_key: str, top_module: str,
                         requirement: str) -> DiagramGenerateRequest:
    """把 rtl-structure@1 转换为单文件生成器请求；无法表达的语义显式拒绝。"""
    if document.presence != "present" or not document.blocks:
        raise InvalidRequestError("结构画布为空，无法推导顶层端口")
    if len(document.blocks) > MAX_BLOCKS:
        raise InvalidRequestError(f"块数超过单文件生成器 {MAX_BLOCKS} 上限")
    if len(document.nets) > MAX_NETS:
        raise InvalidRequestError(f"连线数超过单文件生成器 {MAX_NETS} 上限")
    blocks: list[dict[str, object]] = []
    nets: list[dict[str, object]] = []
    port_ids: dict[tuple[str, str], str] = {}
    block_ids = {key: f"b{index}" for index, key in enumerate(document.block_order)}
    for index, key in enumerate(document.block_order):
        block = document.blocks[key]
        if block.kind == "external":
            raise InvalidRequestError("外部块无法参与代码生成，需人工维护对应源码", block=block.name)
        if block.parent_id is not None:
            raise InvalidRequestError("生成器不支持层级结构，请展平画布后再生成", block=block.name)
        if not block.ports:
            raise InvalidRequestError("生成器要求每个块至少声明一个端口", block=block.name)
        if len(block.ports) > MAX_PORTS_PER_BLOCK:
            raise InvalidRequestError("单块端口数超过生成器上限", block=block.name)
        if block.width > 1024:
            raise InvalidRequestError("块位宽超过生成器 1024 上限", block=block.name)
        if len(block.name) > 40:
            raise InvalidRequestError("块名超过生成器 40 字符上限", block=block.name)
        io_direction = None
        if block.kind == "io":
            if block.io_direction == "inout":
                raise InvalidRequestError("生成器不支持 inout 顶层引脚", block=block.name)
            io_direction = block.io_direction
        ports: list[dict[str, object]] = []
        for port_index, port in enumerate(block.ports):
            if port.direction == "inout":
                raise InvalidRequestError("生成器不支持 inout 端口", block=block.name, port=port.name)
            if port.width > 1024:
                raise InvalidRequestError("端口位宽超过生成器 1024 上限", block=block.name, port=port.name)
            if len(port.name) > 40:
                raise InvalidRequestError("端口名超过生成器 40 字符上限", block=block.name, port=port.name)
            port_ids[(key, port.id)] = f"p{port_index}"
            ports.append({"id": f"p{port_index}", "name": port.name, "direction": port.direction,
                          "width": port.width})
        blocks.append({"id": f"b{index}", "name": block.name, "kind": block.kind, "width": block.width,
                       "depth": block.depth, "io_direction": io_direction, "ports": ports})
    for key in document.net_order:
        net = document.nets[key]
        endpoints = ((net.source.block, net.source.port, "from_module", "from_port"),
                     (net.to.block, net.to.port, "to_module", "to_port"))
        payload: dict[str, object] = {}
        for block_id, port_id, module_key, port_key in endpoints:
            pseudo = port_ids.get((block_id, port_id))
            if pseudo is None:
                # external 块已在上面拒绝；到这里端点必须都能映射。
                raise ArtifactIntegrityError("结构连线端点映射缺失")
            payload[module_key], payload[port_key] = block_ids[block_id], pseudo
        nets.append(payload)
    try:
        return DiagramGenerateRequest.model_validate({
            "design_key": design_key, "top_module": top_module, "requirement": requirement,
            "blocks": blocks, "nets": nets,
        })
    except ValidationError as exc:
        raise InvalidRequestError("结构画布超出单文件生成器能力范围") from exc


def _conflicts(plan: GenerationPlan, source: SourceDraft) -> tuple[str, ...]:
    folded = {file.path.casefold(): file.path for file in source.files}
    return tuple(sorted(folded[item.path.casefold()] for item in plan.files
                        if item.path.casefold() in folded))


def _warnings(plan: GenerationPlan, source: SourceDraft) -> tuple[str, ...]:
    conflicts = _conflicts(plan, source)
    divergent = set(source.divergent_files)
    warnings: list[str] = []
    if conflicts:
        warnings.append("候选与现有文件同名冲突，应用默认拒绝；需要显式 overwrite=true")
        if any(path in divergent for path in conflicts):
            warnings.append("冲突文件存在生成 divergence（已被人工修改），确认应用将覆盖人工修改")
    return tuple(warnings)


def _merge_generation(source: SourceDraft, parsed: GenerationPlan,
                      files: Mapping[str, GenerationFile], *, entry_file: str | None,
                      overwrite: bool) -> tuple[SourceDraft, tuple[str, ...], tuple[str, ...]]:
    """生成应用替换或新增候选文件并更新绑定；divergence 只随显式 overwrite 覆盖。"""
    existing = {file.path: file for file in source.files}
    folded = {path.casefold(): path for path in existing}
    conflicts = sorted({folded[item.path.casefold()] for item in parsed.files
                        if item.path.casefold() in folded})
    if conflicts and not overwrite:
        raise ConflictError("生成候选与现有文件同名冲突：" + ", ".join(conflicts))
    divergent_replaced = tuple(sorted(set(conflicts) & set(source.divergent_files)))
    if len({*(file.path for file in source.files if file.path not in conflicts),
            *(item.path for item in parsed.files)}) > MAX_BUNDLE_FILES:
        raise InvalidRequestError(f"合并后文件数超过 {MAX_BUNDLE_FILES} 个上限")
    drop: set[str] = set()
    applied: dict[str, SourceFile] = {}
    for item in parsed.files:
        candidate = files[item.path]
        target = folded.get(item.path.casefold())
        if target is not None and target != item.path:
            # 大小写不同的同名冲突：移除现有条目，按候选路径新增。
            drop.add(target)
        applied[item.path] = SourceFile(path=item.path, role=candidate.role, size_bytes=candidate.size_bytes,
                                        file_digest=candidate.checksum, artifact=candidate.file_ref)
    # applied 的键在下方构建 merged 时会被 pop 消耗，先固化被替换路径（casefold 等价）供旧绑定过滤。
    applied_paths = {path.casefold() for path in applied}
    merged = [applied.pop(file.path) if file.path in applied and file.path not in drop
              else file for file in source.files if file.path not in drop]
    merged.extend(applied[path] for path in sorted(applied))
    replaced = tuple(sorted(item.path for item in parsed.files if item.path.casefold() in folded))
    bindings = [binding for binding in source.generation if binding.path.casefold() not in applied_paths]
    bindings.extend(GenerationBinding(path=item.path, source_checksum=item.checksum,
                                      structure_semantic_checksum=parsed.structure_semantic_checksum,
                                      generator_version=parsed.generator_version,
                                      mapping=files[item.path].mapping_ref)
                    for item in parsed.files)
    sources = {file.path for file in merged if file.role == "source"}
    if entry_file is not None:
        entry = file_path(entry_file)
        if entry not in sources:
            raise InvalidRequestError("entry_file 必须属于应用后的 source 文件清单")
    elif source.entry_file in sources:
        entry = source.entry_file
    elif len(sources) == 1:
        entry = next(iter(sources))
    else:
        raise InvalidRequestError("应用后存在多个源文件且原入口失效，需要显式提供 entry_file")
    order = [path for path in source.compile_order if path in sources]
    order.extend(sorted(path for path in sources if path not in order))
    try:
        document = SourceDraft.model_validate({
            **source.payload(), "files": [item.model_dump(mode="json") for item in merged],
            "generation": [item.model_dump(mode="json") for item in bindings],
            "entry_file": entry, "compile_order": order, "include_dirs": source.include_dirs,
        })
    except ValidationError as exc:
        raise InvalidRequestError("应用生成候选后的源码清单不满足约束") from exc
    return document, replaced, divergent_replaced


def _result_from_receipt(receipt: dict[str, object]) -> GenerationApplyResult:
    try:
        if receipt.get("schema") != 1:
            raise ValueError("未知生成应用回执 schema")
        applied = receipt["applied"]
        replaced = receipt["replaced"]
        divergent = receipt["divergent"]
        for value in (applied, replaced, divergent):
            if not isinstance(value, list):
                raise ValueError("回执路径字段必须是列表")
        return GenerationApplyResult(
            applied=tuple(str(path) for path in applied),
            replaced=tuple(str(path) for path in replaced),
            divergent=tuple(str(path) for path in divergent),
            source_version=int(receipt["source_version"]),
            source_checksum=str(receipt["source_checksum"]),
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise ArtifactIntegrityError("生成应用回执完整性校验失败") from exc


class AssetGenerationService:
    """结构图生成预览与应用；幂等回执只保存有界身份与版本摘要。"""

    def __init__(self, drafts: DraftAssetService, *, llm: StructuredLLM | None = None) -> None:
        self.drafts = drafts
        self.objects = drafts.documents
        self.database = drafts.store.database
        self._operations = IdeOperationStore(self.database)
        self.llm = llm

    def validate_structure(self, *, scope: ResourceScope, design_id: str) -> dict[str, object]:
        """固定当前双草稿版本做结构静态检查；只读，不进入生成。"""
        self.drafts._design(scope, design_id)
        structure_state, structure = self._current_structure(scope, design_id)
        source_state, source = self._current_source(scope, design_id)
        diagnostics: list[str] = []
        ok = True
        if structure.presence != "present" or not structure.blocks:
            diagnostics.append("结构画布为空，无法推导顶层端口")
            ok = False
        else:
            design = self.drafts.legacy.get(scope=scope, design_id=design_id)
            if design is None:
                raise ResourceNotFoundError("设计不存在")
            try:
                request = structure_to_request(structure, design_key=design.design_key,
                                               top_module=source.top_module,
                                               requirement=_VALIDATE_REQUIREMENT)
            except InvalidRequestError as exc:
                diagnostics.append(exc.message)
                ok = False
            else:
                diagnostics = [f"{issue.code}: {issue.message}" for issue in lint_diagram(request)]
                ok = not diagnostics
        return {"schema": 1, "structure_version": structure_state.version,
                "structure_checksum": structure_state.prepared.checksum,
                "structure_semantic_checksum": structure.semantic_checksum,
                "source_version": source_state.version, "source_checksum": source_state.prepared.checksum,
                "ok": ok, "diagnostics": diagnostics}

    def preview(self, *, scope: ResourceScope, design_id: str, requirement: str, actor: str, now: datetime,
                idempotency_key: str, select_model: Callable[[], LLMSelection] | None = None,
                model_request: dict | None = None) -> GenerationSession:
        """生成候选 RTL 并登记会话；不改草稿，幂等键绑定同一请求返回同一会话。"""
        self.drafts._actor(actor)
        self.drafts._design(scope, design_id, write=True)
        operation = IdeOperation.bind(
            scope_key=scope.scope_key, actor=actor, operation="generate_preview",
            resource=f"designs/{design_id}/generate", key=idempotency_key,
            request={"requirement": requirement, **({"model_selection": model_request} if model_request else {})},
        )
        replay = self._operations.read(operation)
        if replay is not None:
            generation_id = replay.get("generation_id")
            if not isinstance(generation_id, str):
                raise ArtifactIntegrityError("生成预览回执完整性校验失败")
            # 同键重放：读回同一会话并标记 replayed，HTTP 层据此返回 200 而非 201。
            return replace(self.get(scope=scope, design_id=design_id, generation_id=generation_id),
                           replayed=True)
        source_state, source = self._current_source(scope, design_id)
        structure_state, structure = self._current_structure(scope, design_id)
        design = self.drafts.legacy.get(scope=scope, design_id=design_id)
        if design is None:
            raise ResourceNotFoundError("设计不存在")
        request = structure_to_request(structure, design_key=design.design_key,
                                       top_module=source.top_module, requirement=requirement)
        selection = select_model() if select_model is not None else None
        view = generate_diagram_rtl(request, env={}, root=repository_root(), llm=self.llm, selection=selection)
        candidates = tuple(self._upload_candidate(design_id, item, structure.semantic_checksum, view)
                           for item in view.files)
        plan = GenerationPlan(
            generator_version=GENERATOR_VERSION,
            structure_version=structure_state.version, structure_checksum=structure_state.prepared.checksum,
            structure_semantic_checksum=structure.semantic_checksum,
            source_version=source_state.version, source_checksum=source_state.prepared.checksum,
            entry_suggestion=self._entry_suggestion(source, tuple(item.path for item in candidates)),
            total_bytes=sum(item.size_bytes for item in candidates),
            checks=view.checks, warnings=view.warnings, provenance=view.provenance, model=view.model,
            mode=view.mode, spec_source=view.spec_source, spec_digest=view.spec_digest, attempts=view.attempts,
            files=tuple(GenerationFileSpec(path=item.path, role=item.role, checksum=item.checksum,
                                           size_bytes=item.size_bytes, file_ref=item.file_ref,
                                           mapping_ref=item.mapping_ref) for item in candidates),
        )
        generation_id = uuid4().hex
        projection = plan.projection()
        checksum = text_bundle_digest(projection)
        self._insert_session(scope, design_id, generation_id, projection, checksum, actor, now)
        receipt = {"schema": 1, "generation_id": generation_id, "preview_checksum": checksum}
        with self.database.connection() as conn:
            self._operations.insert(conn, operation, receipt, now)
        return self.get(scope=scope, design_id=design_id, generation_id=generation_id)

    def get(self, *, scope: ResourceScope, design_id: str, generation_id: str) -> GenerationSession:
        """读取会话并复验预览摘要；conflicts/warnings 按当前草稿重新计算。"""
        self.drafts._design(scope, design_id)
        row = self._session(scope, design_id, generation_id)
        plan = self._plan_from_row(row)
        _, source = self._current_source(scope, design_id)
        files = self._files_from_row(design_id, plan)
        return GenerationSession(design_id=design_id, generation_id=generation_id, plan=plan,
                                 preview_checksum=str(row["preview_checksum"]), files=files,
                                 conflicts=_conflicts(plan, source), warnings=_warnings(plan, source))

    def apply(self, *, scope: ResourceScope, design_id: str, generation_id: str, entry_file: str | None,
              overwrite: bool, expected_source_version: int, expected_source_checksum: str,
              expected_structure_version: int, expected_structure_checksum: str,
              actor: str, now: datetime, idempotency_key: str) -> GenerationApplyResult:
        """按会话应用生成候选；双 CAS 前检与会话一致性复验，回执在保存成功后独立登记。"""
        self.drafts._actor(actor)
        self.drafts._design(scope, design_id, write=True)
        row = self._session(scope, design_id, generation_id)
        plan = self._plan_from_row(row)
        operation = IdeOperation.bind(
            scope_key=scope.scope_key, actor=actor, operation="apply_generation",
            resource=f"designs/{design_id}/generations/{generation_id}", key=idempotency_key,
            request={"generation_id": generation_id, "entry_file": entry_file, "overwrite": overwrite,
                     "source": {"version": expected_source_version, "checksum": expected_source_checksum},
                     "structure": {"version": expected_structure_version,
                                   "checksum": expected_structure_checksum}},
        )
        replay = self._operations.read(operation)
        if replay is not None:
            return _result_from_receipt(replay)
        source_state, source = self._current_source(scope, design_id)
        structure_state, structure = self._current_structure(scope, design_id)
        if (source_state.version, source_state.prepared.checksum) != (
                expected_source_version, expected_source_checksum):
            raise PreconditionFailedError("源码草稿已变化")
        if (structure_state.version, structure_state.prepared.checksum) != (
                expected_structure_version, expected_structure_checksum):
            raise PreconditionFailedError("结构草稿已变化")
        if (plan.source_checksum, plan.structure_checksum) != (
                expected_source_checksum, expected_structure_checksum):
            raise ConflictError("预览基于的草稿状态与应用声明不一致，请重新生成预览")
        if structure.semantic_checksum != plan.structure_semantic_checksum:
            raise ArtifactIntegrityError("结构语义摘要与会话预览不一致")
        files = {item.path: item for item in self._files_from_row(design_id, plan)}
        document, replaced, divergent = _merge_generation(source, plan, files, entry_file=entry_file,
                                                          overwrite=overwrite)
        saved = self.drafts.save(scope=scope, document=document, expected_version=expected_source_version,
                                 expected_checksum=expected_source_checksum, actor=actor, now=now)
        applied = tuple(item.path for item in plan.files)
        receipt = {"schema": 1, "generation_id": generation_id, "design_id": design_id,
                   "applied": list(applied), "replaced": list(replaced), "divergent": list(divergent),
                   "source_version": saved.version, "source_checksum": saved.prepared.checksum}
        with self.database.connection() as conn:
            self._operations.insert(conn, operation, receipt, now)
        return GenerationApplyResult(applied=applied, replaced=replaced, divergent=divergent,
                                     source_version=saved.version, source_checksum=saved.prepared.checksum)

    def _current_source(self, scope: ResourceScope, design_id: str) -> tuple[AssetDraftState, SourceDraft]:
        try:
            state, document = self.drafts.read(scope=scope, design_id=design_id, kind="source")
        except ResourceNotFoundError as exc:
            raise ConflictError("设计尚未切换独立草稿 authority，无法生成") from exc
        if not isinstance(document, SourceDraft):
            raise ArtifactIntegrityError("源码草稿类型异常")
        return state, document

    def _current_structure(self, scope: ResourceScope, design_id: str) -> tuple[AssetDraftState, StructureDocument]:
        try:
            state, document = self.drafts.read(scope=scope, design_id=design_id, kind="structure")
        except ResourceNotFoundError as exc:
            raise ConflictError("设计尚未切换独立草稿 authority，无法生成") from exc
        if not isinstance(document, StructureDocument):
            raise ArtifactIntegrityError("结构草稿类型异常")
        return state, document

    @staticmethod
    def _entry_suggestion(source: SourceDraft, paths: tuple[str, ...]) -> str | None:
        sources = {file.path for file in source.files if file.role == "source"} | set(paths)
        if source.entry_file is not None and source.entry_file in sources:
            return None
        return paths[0]

    def _upload_candidate(self, design_id: str, view_file: CandidateFile, semantic: str,
                          view: DiagramGenerateView) -> GenerationFile:
        """上传候选正文与生成映射；内容寻址登记，摘要不匹配即失败。"""
        path, text = view_file.path, view_file.text
        data = text.encode("utf-8")
        checksum = text_digest(text)
        file_ref = self.objects.artifacts.put_bytes(
            run_id=design_namespace(design_id), name=f"generated_{checksum[7:]}",
            data=data, kind=ArtifactKind.RTL, filename=PurePosixPath(path).name,
        )
        if file_ref.checksum != checksum or file_ref.size_bytes != len(data):
            raise ArtifactIntegrityError("生成候选上传摘要与原始字节不符")
        mapping = {
            "schema": 1, "generator_version": GENERATOR_VERSION, "path": path,
            "file_checksum": checksum, "structure_semantic_checksum": semantic,
            # 检查结论与来源元数据属于整个生成视图，逐文件映射里原样记录以便追溯。
            "checks": list(view.checks), "warnings": list(view.warnings),
            "provenance": view.provenance, "model": view.model, "mode": view.mode,
            "spec_source": view.spec_source, "spec_digest": view.spec_digest,
        }
        mapping_bytes = json.dumps(mapping, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":")).encode("utf-8")
        mapping_ref = self.objects.artifacts.put_bytes(
            run_id=design_namespace(design_id), name=f"genmap_{sha256_of(mapping_bytes)[7:]}",
            data=mapping_bytes, kind=ArtifactKind.GENERATION_MAP, media_type="application/json",
            filename=PurePosixPath(path).stem + ".genmap.json",
        )
        if mapping_ref.checksum != sha256_of(mapping_bytes) or mapping_ref.size_bytes != len(mapping_bytes):
            raise ArtifactIntegrityError("生成映射上传摘要与原始字节不符")
        return GenerationFile(path=path, role="source", text=text, checksum=checksum,
                              size_bytes=len(data), file_ref=file_ref, mapping_ref=mapping_ref)

    def _insert_session(self, scope: ResourceScope, design_id: str, generation_id: str,
                        projection: dict[str, object], checksum: str, actor: str, now: datetime) -> None:
        with self.database.transaction() as conn:
            self.database.execute(
                conn, "INSERT INTO platform_design_generation_sessions "
                "(scope_key,design_id,generation_id,preview_json,preview_checksum,created_by,created_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (scope.scope_key, design_id, generation_id,
                 json.dumps(projection, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                 checksum, actor, now.replace(tzinfo=None)),
            )

    def _session(self, scope: ResourceScope, design_id: str, generation_id: str) -> dict[str, object]:
        with self.database.connection() as conn:
            row = self.database.fetch_one(
                conn, "SELECT preview_json,preview_checksum FROM platform_design_generation_sessions "
                "WHERE scope_key=%s AND design_id=%s AND generation_id=%s",
                (scope.scope_key, design_id, generation_id),
            )
        if row is None:
            raise ResourceNotFoundError("生成会话不存在")
        return row

    def _plan_from_row(self, row: dict[str, object]) -> GenerationPlan:
        try:
            projection = json.loads(str(row["preview_json"]))
            if projection.get("schema") != 1 or text_bundle_digest(projection) != row["preview_checksum"]:
                raise ValueError("预览摘要不匹配")
            if projection.get("generator_version") != GENERATOR_VERSION:
                raise ValueError("生成器版本与会话预览不一致")
            if projection.get("spec_source") not in ("registry", "requirement"):
                raise ValueError("规格来源非法")
            if projection.get("mode") not in ("live", "record", "replay", "scripted"):
                raise ValueError("生成模式非法")
            model, spec_digest = projection["model"], projection["spec_digest"]
            if model is not None and not isinstance(model, str):
                raise ValueError("模型标识类型非法")
            if spec_digest is not None and not isinstance(spec_digest, str):
                raise ValueError("规格摘要类型非法")
            checks, gen_warnings = projection["checks"], projection["warnings"]
            if (not isinstance(checks, list) or not isinstance(gen_warnings, list)
                    or any(not isinstance(value, str) for value in (*checks, *gen_warnings))):
                raise ValueError("生成检查结论类型非法")
            versions = (int(projection["structure_version"]), int(projection["source_version"]))
            if any(value < 0 for value in versions) or int(projection["attempts"]) < 1:
                raise ValueError("预览版本或尝试次数非法")
            suggestion = projection["entry_suggestion"]
            if suggestion is not None and not isinstance(suggestion, str):
                raise ValueError("入口建议类型非法")
            files: list[GenerationFileSpec] = []
            for item in projection["files"]:
                file_ref, mapping_ref = item["file_ref"], item["mapping_ref"]
                if not isinstance(file_ref, dict) or not isinstance(mapping_ref, dict):
                    raise ValueError("预览文件引用缺失")
                files.append(GenerationFileSpec(
                    path=str(item["path"]), role=str(item["role"]), checksum=str(item["checksum"]),
                    size_bytes=int(item["size_bytes"]),
                    file_ref=ArtifactRef.model_validate(file_ref),
                    mapping_ref=ArtifactRef.model_validate(mapping_ref),
                ))
            if not 1 <= len(files) <= MAX_BUNDLE_FILES:
                raise ValueError("预览文件数越界")
            if any(item.role != "source" for item in files):
                raise ValueError("生成候选角色非法")
            if any(not 1 <= item.size_bytes <= MAX_SOURCE_BYTES for item in files):
                raise ValueError("候选文件大小越界")
            return GenerationPlan(
                generator_version=GENERATOR_VERSION,
                structure_version=versions[0], structure_checksum=str(projection["structure_checksum"]),
                structure_semantic_checksum=str(projection["structure_semantic_checksum"]),
                source_version=versions[1], source_checksum=str(projection["source_checksum"]),
                entry_suggestion=suggestion, total_bytes=int(projection["total_bytes"]),
                checks=tuple(checks), warnings=tuple(gen_warnings),
                provenance=str(projection["provenance"]), model=model,
                mode=str(projection["mode"]), spec_source=str(projection["spec_source"]),
                spec_digest=spec_digest, attempts=int(projection["attempts"]),
                files=tuple(files),
            )
        except (KeyError, ValueError, TypeError, ValidationError) as exc:
            raise ArtifactIntegrityError("生成会话预览完整性校验失败") from exc

    def _files_from_row(self, design_id: str, plan: GenerationPlan) -> tuple[GenerationFile, ...]:
        """从内容寻址对象重建候选正文；引用、摘要与映射必须与会话预览一致。"""
        files: list[GenerationFile] = []
        for spec in plan.files:
            if spec.file_ref is None or spec.mapping_ref is None:
                raise ArtifactIntegrityError("生成会话缺少候选文件引用")
            if spec.file_ref.run_id != design_namespace(design_id) or spec.file_ref.kind is not ArtifactKind.RTL:
                raise ArtifactIntegrityError("生成候选引用不属于当前设计")
            if (spec.mapping_ref.run_id != design_namespace(design_id)
                    or spec.mapping_ref.kind is not ArtifactKind.GENERATION_MAP):
                raise ArtifactIntegrityError("生成映射引用不属于当前设计")
            try:
                text = self.objects.read_ref(spec.file_ref).decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ArtifactIntegrityError("生成候选不是合法 UTF-8") from exc
            if text_digest(text) != spec.checksum:
                raise ArtifactIntegrityError("生成候选与会话预览摘要不一致")
            self._mapping_from_ref(spec.mapping_ref, spec.path, spec.checksum, plan)
            files.append(GenerationFile(path=spec.path, role=spec.role, text=text, checksum=spec.checksum,
                                        size_bytes=spec.size_bytes, file_ref=spec.file_ref,
                                        mapping_ref=spec.mapping_ref))
        return tuple(files)

    def _mapping_from_ref(self, ref: ArtifactRef, path: str, checksum: str,
                          plan: GenerationPlan) -> dict[str, object]:
        try:
            payload = json.loads(self.objects.read_ref(ref).decode("utf-8"))
            if payload.get("schema") != 1:
                raise ValueError("未知生成映射 schema")
            if (payload.get("path") != path or payload.get("file_checksum") != checksum
                    or payload.get("structure_semantic_checksum") != plan.structure_semantic_checksum
                    or payload.get("generator_version") != plan.generator_version):
                raise ValueError("生成映射与候选文件或会话预览不一致")
            return payload
        except (ValueError, TypeError, AttributeError, UnicodeDecodeError) as exc:
            raise ArtifactIntegrityError("生成映射完整性校验失败") from exc
