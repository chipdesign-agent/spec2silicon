"""v2 工作流服务层：把注册表、Artifact、依赖快照与 EDA 适配器装配成节点可用的门面。

分工（与旧 ``app.graph.deps`` 同精神，但独立实现）：

* 节点只做"读 State → 调服务 → 返回增量字段"，不直接碰磁盘路径或子进程；
* 规格、RTL、阶段报告、依赖清单全部经 :class:`ArtifactStore` 落成带 version + checksum 的引用；
* 候选 RTL 的**文本**只在这里落盘：写进 ``scratch/v2-candidates/<run_id>/``，
  不写 ``examples/generated``、不覆盖任何既有文件；
* 覆盖率 / 形式 / 综合 / 原理图 / 后端由 :class:`EdaStagesV2` 独立装配；
  工具缺失、PDK 未登记、多时钟后端都在运行期返回显式状态，不假装成功。
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.agent.debug_policy import contract_settings_from_env
from app.agent.llm import StructuredLLM, generate_structured
from app.agent.patches import ContractSettings, PatchRejected, contract_from_spec, extract_interface
from app.agent.provenance import ENV_MODE
from app.agent.v2.debugger import V2Debugger
from app.agent.v2.designer import V2RTLDesigner
from app.agent.v2.llm import build_v2_llm
from app.agent.v2.prompts import build_spec_prompt_v2
from app.errors import (
    ConfigurationError,
    DesignGenerationError,
    SpecValidationError,
    StateContractError,
    UnsupportedToolError,
    WorkflowStateError,
)
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.specification import DesignSpec
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import repository_root, scratch_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.verilator import VerilatorAdapter
from app.workflow.v2.dependencies import (
    DependencyManifest,
    EnvironmentIdentity,
    capture_dependencies,
    verify_dependencies,
)
from app.workflow.v2.eda import EdaStagesV2, materialize_candidate, parse_trusted
from app.workflow.v2.registry import (
    DesignProfile,
    get_design_profile,
    load_registered_spec,
    validate_specification,
)
from app.workflow.v2.schemas import StageResultV2, WorkflowOptionsV2, WorkflowRequestV2
from app.workflow.v2.simulation import CocotbSimulation
from app.workflow.v2.state import StageRecordV2

#: 已接通的阶段；新增阶段必须同时提供结构化证据，否则装配期直接拒绝。
_IMPLEMENTED_STAGES: frozenset[str] = frozenset(
    {
        "spec", "design", "lint", "visible", "hidden", "debug",
        "coverage", "formal", "synth", "schematic", "backend",
    }
)


def _text(env: Mapping[str, str], key: str) -> str:
    return (env.get(key) or "").strip()


@dataclass(frozen=True)
class WorkflowServicesV2:
    """一次 v2 运行的全部依赖（不含可变状态）。"""

    run_id: str
    root: Path
    store: ArtifactStore
    example_dir: Path
    candidates_dir: Path
    profile: DesignProfile
    request: WorkflowRequestV2
    options: WorkflowOptionsV2
    environment: EnvironmentIdentity
    llm: StructuredLLM | None
    llm_label: str
    linter: VerilatorAdapter
    simulation: CocotbSimulation
    designer: V2RTLDesigner
    debugger: V2Debugger
    #: 工具证据阶段的实现；未装配时为 None，节点会显式拒绝而不是跳过。
    eda: EdaStagesV2 | None = None

    # ------------------------------------------------------------------ 命名

    @property
    def design(self) -> str:
        return self.profile.design

    @property
    def rtl_name(self) -> str:
        return f"{self.profile.design}.sv"

    # ------------------------------------------------------------------ 规格

    def read_specification(self, ref: ArtifactRef) -> DesignSpec:
        try:
            return DesignSpec.model_validate_json(self.store.read_bytes(ref))
        except ValidationError as exc:
            raise SpecValidationError("规格 Artifact 不是结构化 DesignSpec", uri=ref.uri) from exc

    def resolve_specification(self) -> tuple[DesignSpec, ArtifactRef]:
        """按请求来源得到规格，并统一归档成 SPEC Artifact。"""
        source = self.request.spec_source
        if source == "artifact":
            reference = self.request.spec_artifact
            if reference is None:  # pragma: no cover - 请求模型已保证
                raise WorkflowStateError("spec_source=artifact 但缺少规格引用")
            try:
                spec = DesignSpec.model_validate_json(self.store.read_bytes(reference))
            except ValidationError as exc:
                raise SpecValidationError("输入的规格 Artifact 不是结构化 DesignSpec") from exc
        elif source == "registered":
            spec = load_registered_spec(self.profile, root=self.root)
        else:
            baseline = load_registered_spec(self.profile, root=self.root)
            rendered = build_spec_prompt_v2(self.profile, baseline, self.request.requirement)
            spec = generate_structured(self.llm, prompt=rendered.text, schema=DesignSpec)
        spec = validate_specification(self.profile, spec, root=self.root)
        ref = self.store.put_text(
            run_id=self.run_id,
            name=f"{self.design}_v2_spec",
            text=spec.model_dump_json(indent=2),
            kind=ArtifactKind.SPEC,
            media_type="application/json; charset=utf-8",
            filename="spec.json",
        )
        return spec, ref

    # ------------------------------------------------------------------ RTL

    def store_rtl(self, text: str) -> ArtifactRef:
        return self.store.put_text(
            run_id=self.run_id,
            name=f"{self.design}_v2_rtl",
            text=text,
            kind=ArtifactKind.RTL,
            media_type="text/x-systemverilog",
            filename=self.rtl_name,
        )

    def read_rtl(self, ref: ArtifactRef) -> str:
        return self.store.read_text(ref)

    def materialize(self, ref: ArtifactRef) -> Path:
        """把 RTL Artifact 落到 scratch 的真实文件；内容相同即复用，绝不覆盖。"""
        return materialize_candidate(
            self.store, self.candidates_dir, self.design, ref
        )

    def relative_rtl(self, path: Path) -> str:
        return self.simulation.relative_rtl(path)

    def check_interface(self, text: str, spec: DesignSpec) -> None:
        """候选 RTL 的端口/参数必须与已校验规格一致。"""
        try:
            contract_from_spec(spec).check(extract_interface(text), require_design_name=True)
        except PatchRejected as exc:
            raise DesignGenerationError(
                "候选 RTL 的接口与规格不一致", detail=exc.message, rejection=exc.code
            ) from exc

    # ------------------------------------------------------------------ 依赖快照

    def capture_manifest(
        self, specification: ArtifactRef, rtl: ArtifactRef
    ) -> tuple[DependencyManifest, ArtifactRef]:
        manifest = capture_dependencies(
            profile=self.profile,
            specification=specification,
            rtl=rtl,
            options=self.options,
            store=self.store,
            root=self.root,
            environment=self.environment,
        )
        ref = self.store.put_json(
            run_id=self.run_id,
            name=f"{self.design}_v2_dependency_manifest",
            payload=manifest.model_dump(mode="json"),
            kind=ArtifactKind.REPORT,
            filename="dependency_manifest.json",
        )
        return manifest, ref

    def read_manifest(self, ref: ArtifactRef) -> DependencyManifest:
        payload = json.loads(self.store.read_bytes(ref))
        return DependencyManifest.model_validate(payload)

    def verify_manifest(self, ref: ArtifactRef) -> DependencyManifest:
        manifest = self.read_manifest(ref)
        verify_dependencies(manifest, store=self.store, root=self.root)
        return manifest

    # ------------------------------------------------------------------ 阶段记录

    def stage_report(
        self, result: StageResultV2, detail: Mapping[str, object] | None = None
    ) -> ArtifactRef:
        return self.store.put_json(
            run_id=self.run_id,
            name=f"{self.design}_v2_{result.stage}_stage",
            payload={
                "schema_version": 2,
                "result": result.model_dump(mode="json"),
                "detail": dict(detail or {}),
            },
            kind=ArtifactKind.REPORT,
            filename=f"{result.stage}_stage.json",
        )

    def record(
        self, result: StageResultV2, detail: Mapping[str, object] | None = None
    ) -> StageRecordV2:
        return StageRecordV2(
            stage=result.stage,
            status=result.status,
            attempt=result.attempt,
            rtl_checksum=result.rtl_checksum,
            report=self.stage_report(result, detail),
        )

    def read_stage(self, record: StageRecordV2) -> tuple[StageResultV2, dict[str, object]]:
        payload = json.loads(self.store.read_bytes(record.report))
        result = StageResultV2.model_validate(payload["result"])
        if (result.stage, result.attempt) != (record.stage, record.attempt) or (
            result.status != record.status
        ):
            raise StateContractError(
                "阶段报告与历史记录不一致，拒绝拼接证据", uri=record.report.uri
            )
        return result, dict(payload.get("detail") or {})

    def all_stage_results(
        self, history: Sequence[StageRecordV2]
    ) -> tuple[StageResultV2, ...]:
        return tuple(self.read_stage(record)[0] for record in history)

    @staticmethod
    def latest(history: Sequence[StageRecordV2], stage: str) -> StageRecordV2 | None:
        selected: StageRecordV2 | None = None
        for record in history:
            if record.stage != stage:
                continue
            if selected is None or record.attempt > selected.attempt:
                selected = record
        return selected


def build_services(
    request: WorkflowRequestV2,
    *,
    run_id: str,
    env: Mapping[str, str] | None = None,
    root: Path | None = None,
    store: ArtifactStore | None = None,
    executor: ProcessExecutor | None = None,
    record_dir: Path | str | None = None,
    opener: object | None = None,
    contract: ContractSettings | None = None,
    environment: EnvironmentIdentity | None = None,
) -> WorkflowServicesV2:
    """装配一次 v2 运行；任何"未实现 / 配置不齐"都在这里失败。"""
    env_map = dict(env) if env is not None else dict(os.environ)
    root_path = (root or repository_root()).resolve()
    profile = get_design_profile(request.design, root=root_path)
    request.validate_profile(profile)

    blocked = tuple(
        name for name in request.options.required_stages() if name not in _IMPLEMENTED_STAGES
    )
    if blocked:
        raise UnsupportedToolError(
            "v2 工作流尚未接入这些阶段；请显式关闭对应选项后再运行",
            stages=list(blocked),
        )
    if request.options.trace_format == "fst":
        raise UnsupportedToolError(
            "v2 仿真暂未接通 FST 波形（只支持 vcd/none）", trace_format="fst"
        )
    if request.llm_mode is not None and _text(env_map, ENV_MODE) != request.llm_mode:
        raise ConfigurationError(
            "请求的 LLM 模式与环境变量 LLM_MODE 不一致（不按请求偷偷切换模式）",
            requested=request.llm_mode,
            environment=_text(env_map, ENV_MODE) or None,
        )

    needs_llm = (
        request.rtl.kind == "generate"
        or request.spec_source == "llm"
        or request.options.max_debug_attempts > 0
    )
    llm: StructuredLLM | None = None
    llm_label = "无（本次请求不需要模型）"
    if needs_llm:
        selection = build_v2_llm(env_map, record_dir=record_dir, opener=opener)
        llm = selection.client
        llm_label = selection.describe()

    example_dir = root_path / "examples" / request.design
    if not (example_dir / "Makefile").is_file():
        raise ConfigurationError("示例目录缺少 Makefile，无法仿真", example_dir=str(example_dir))
    resolved_store = store or ArtifactStore(root_path / "artifacts")
    resolved_executor = executor or ProcessExecutor()
    sim_runner = CocotbRunner(
        resolved_executor, resolved_store, example_dir=example_dir, design=request.design
    )
    simulation = CocotbSimulation(
        sim_runner,
        resolved_store,
        root=root_path,
        example_dir=example_dir,
        profile=profile,
        options=request.options,
    )
    candidates_dir = scratch_root() / "v2-candidates" / run_id
    eda = EdaStagesV2(
        run_id=run_id,
        executor=resolved_executor,
        store=resolved_store,
        root=root_path,
        candidates_dir=candidates_dir,
        profile=profile,
        options=request.options,
        simulation=simulation,
        env=env_map,
        trusted=parse_trusted(_text(env_map, "CDA_V2_EDA_TRUSTED")),
    )
    contract_settings = contract or contract_settings_from_env()

    return WorkflowServicesV2(
        run_id=run_id,
        root=root_path,
        store=resolved_store,
        example_dir=example_dir,
        candidates_dir=candidates_dir,
        profile=profile,
        request=request,
        options=request.options,
        environment=environment or EnvironmentIdentity(),
        llm=llm,
        llm_label=llm_label,
        linter=VerilatorAdapter(resolved_executor),
        simulation=simulation,
        designer=V2RTLDesigner(llm, profile=profile, label=llm_label),
        debugger=V2Debugger(llm, profile=profile, contract=contract_settings, label=llm_label),
        eda=eda,
    )
