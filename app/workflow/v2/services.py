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
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import ValidationError

from app.agent.debug_policy import contract_settings_from_env
from app.agent.failure_classifier import ControlRun
from app.agent.llm import StructuredLLM, generate_structured
from app.agent.llm_budget import CallBudgetLLM
from app.agent.patches import ContractSettings, PatchRejected, contract_from_spec, extract_interface
from app.agent.provenance import ENV_MODE, ENV_MODEL
from app.agent.v2.bundle_contract import check_bundle_interface
from app.agent.v2.debugger import V2Debugger
from app.agent.v2.designer import V2RTLDesigner
from app.agent.v2.llm import build_v2_llm
from app.agent.v2.prompts import build_spec_prompt_v2
from app.errors import (
    ChipDesignError,
    ConfigurationError,
    DesignGenerationError,
    InvalidRequestError,
    SpecValidationError,
    StateContractError,
    UnsupportedToolError,
    WorkflowStateError,
)
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.results import LintSummary
from app.models.rtl_bundle import BundleTextInput, RTLBundle, SourceText
from app.models.specification import DesignSpec
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import repository_root, scratch_root
from app.settings.providers import resolve_llm_config
from app.storage.artifact_store import ArtifactStore
from app.storage.factory import StorageSettings
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.rtl_bundle import copy_bundle, materialize_bundle, read_bundle, store_bundle
from app.tools.eda.verilator import VerilatorAdapter
from app.workflow.v2.contracts import Sha256, Visibility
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
from app.workflow.v2.schemas import (
    BundleRTLInput,
    EdaStageName,
    GeneratedRTLInput,
    ResumedFromV2,
    ResumeStageV2,
    StageResultV2,
    WorkflowOptionsV2,
    WorkflowReportV2,
    WorkflowRequestV2,
)
from app.workflow.v2.simulation import CocotbSimulation, SimulationOutcome, validate_simulation_stage
from app.workflow.v2.state import StageRecordV2

#: 已接通的阶段；新增阶段必须同时提供结构化证据，否则装配期直接拒绝。
_IMPLEMENTED_STAGES: frozenset[str] = frozenset(
    {
        "spec", "design", "lint", "visible", "hidden", "debug",
        "coverage", "mutation", "formal", "synth", "schematic", "backend",
    }
)


def _text(env: Mapping[str, str], key: str) -> str:
    return (env.get(key) or "").strip()


def _same_artifact(left: ArtifactRef, right: ArtifactRef) -> bool:
    """引用同一份内容（允许版本号不同，只要来源 run、名称与摘要一致）。"""
    return (left.run_id, left.name, left.checksum) == (
        right.run_id,
        right.name,
        right.checksum,
    )


@dataclass(frozen=True)
class ResumePlanV2:
    """续跑计划：复用 base run 的规格（与可选 RTL），只实跑入口阶段及其后。

    ``rtl`` / ``dependency_manifest`` 在 ``generate`` 输入下为 None——候选 RTL
    还没生成，依赖清单由 design 节点在拿到 RTL 后重新冻结。
    """

    stage: ResumeStageV2
    base_run_id: str
    base_report: ArtifactRef
    base_rtl_checksum: Sha256
    environment: EnvironmentIdentity
    specification: ArtifactRef
    rtl: ArtifactRef | None = None
    dependency_manifest: ArtifactRef | None = None
    #: eda 入口收窄后的实跑阶段；None 表示所有已启用阶段。
    eda_stages: tuple[EdaStageName, ...] | None = None
    base_bundle_digest: Sha256 | None = None
    rtl_bundle: RTLBundle | None = None

    def resumed_from(self, rtl: ArtifactRef | None, bundle: RTLBundle | None = None) -> ResumedFromV2:
        """按本次实际使用的 RTL 生成溯源；RTL 缺失说明工作流本身没跑通。"""
        if rtl is None:
            raise WorkflowStateError("续跑报告缺少候选 RTL，无法登记溯源")
        return ResumedFromV2(
            base_run_id=self.base_run_id,
            stage=self.stage,
            base_report=self.base_report,
            base_rtl_checksum=self.base_rtl_checksum,
            rtl_overridden=(self.base_bundle_digest != bundle.digest if bundle is not None else
                            self.base_bundle_digest is not None or self.base_rtl_checksum != rtl.checksum),
            base_bundle_digest=self.base_bundle_digest,
            eda_stages=self.eda_stages,
        )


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
    #: 续跑计划；为 None 表示一次全新运行（从 spec 起跑）。
    resume_plan: ResumePlanV2 | None = None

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
        if self.profile.scene_manifest is not None:
            from app.verification.packages.scenes import load_scene_manifest
            matrix_path = self.root / self.profile.scene_manifest
            matrix = load_scene_manifest(matrix_path)
            matrix.check_parameters(self.profile.parameter_values)
            identifiers = {item.id for item in (*spec.functional_requirements, *spec.corner_cases)}
            if any(not set(scene.requirements) <= identifiers for scene in matrix.scenes):
                raise SpecValidationError("场景矩阵引用了规格中未登记的需求")
            self.store.put_file(run_id=self.run_id, name=f"{self.design}_v2_scene_manifest",
                                source=matrix_path, kind=ArtifactKind.REPORT,
                                media_type="application/json", filename="scenes.json")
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
        if self.profile.verification_package != "legacy":
            return store_bundle(self.store, self.run_id, BundleTextInput(
                top=self.design, entry_file=self.rtl_name,
                files=(SourceText(path=self.rtl_name, text=text),),
                parameters=self.profile.parameter_values,
            )).entry
        return self.store.put_text(
            run_id=self.run_id,
            name=f"{self.design}_v2_rtl",
            text=text,
            kind=ArtifactKind.RTL,
            media_type="text/x-systemverilog",
            filename=self.rtl_name,
        )

    def store_bundle_input(self, source: BundleTextInput) -> ArtifactRef:
        if source.top != self.design or source.parameters != self.profile.parameter_values:
            raise DesignGenerationError("工程与登记Profile的top或参数不一致")
        return store_bundle(self.store, self.run_id, source).entry

    def read_rtl(self, ref: ArtifactRef) -> str:
        return self.store.read_text(ref)

    def bundle_for(self, ref: ArtifactRef) -> RTLBundle | None:
        declared = self.request.rtl
        if isinstance(declared, BundleRTLInput) and declared.artifact == ref:
            bundle = declared.bundle
        else:
            manifest = self.store.latest(ref.run_id, ref.name + "_bundle")
            if manifest is None:
                if ref.name.startswith("rtl_bundle_"):
                    raise StateContractError("工程entry缺少完整清单，不允许降级为单文件")
                return None
            bundle = RTLBundle.model_validate_json(self.store.read_bytes(manifest))
        if bundle.entry != ref or bundle.top != self.design:
            raise StateContractError("工程清单与候选entry身份不一致")
        if bundle.parameters != self.profile.parameter_values:
            raise StateContractError("工程有效参数与当前Profile不一致")
        read_bundle(self.store, bundle)
        return bundle

    def check_candidate(self, ref: ArtifactRef, spec: DesignSpec) -> None:
        bundle = self.bundle_for(ref)
        if bundle is None:
            self.check_interface(self.read_rtl(ref), spec)
        else:
            check_bundle_interface(read_bundle(self.store, bundle), bundle, spec)

    def candidate_artifacts(self, ref: ArtifactRef) -> tuple[ArtifactRef, ...]:
        bundle = self.bundle_for(ref)
        if bundle is None:
            return (ref,)
        manifest = self.store.latest(ref.run_id, ref.name + "_bundle")
        return (*(item.artifact for item in bundle.files), *((manifest,) if manifest else ()))

    def lint_candidate(self, ref: ArtifactRef) -> LintSummary:
        bundle = self.bundle_for(ref)
        if bundle is not None:
            return self.linter.lint_bundle(
                run_id=self.run_id, store=self.store, design=self.design, bundle=bundle,
                verification_package=self.profile.verification_package,
                timeout_s=self.options.timeout_s,
            )
        return self.linter.lint(run_id=self.run_id, store=self.store, design=self.design,
                                rtl=self.materialize(ref), timeout_s=self.options.timeout_s)

    def simulate_candidate(self, ref: ArtifactRef, *, visibility: Visibility, attempt: int,
                           manifest_ref: ArtifactRef | None) -> SimulationOutcome:
        bundle = self.bundle_for(ref)
        kwargs = {}
        if bundle is not None:
            manifest = self.verify_manifest(manifest_ref) if manifest_ref is not None else None
            if manifest is None or manifest.rtl_bundle != bundle:
                raise StateContractError("多文件仿真缺少匹配的依赖清单")
            kwargs = {"bundle": bundle, "verification_files": tuple(
                self.root / item.path for item in manifest.files),
                "verification_digest": manifest.verification_digest}
        return self.simulation.run(run_id=self.run_id, rtl_path=self.materialize(ref),
                                   visibility=visibility, attempt=attempt, **kwargs)

    def golden_control(self, manifest_ref: ArtifactRef | None) -> ControlRun:
        """控制运行沿用同一验证闭包；不向调用者返回私有诊断。"""
        manifest = self.verify_manifest(manifest_ref) if manifest_ref is not None else None
        return self.simulation.control(run_id=self.run_id,
            verification_files=() if manifest is None else tuple(self.root / item.path for item in manifest.files),
            verification_digest=None if manifest is None else manifest.verification_digest)

    def validate_simulation_stage(self, result: StageResultV2, *, visibility: Visibility,
                                  manifest: DependencyManifest, require_passed: bool = True,
                                  reuse: bool = False) -> None:
        """复用统一原生判读口径，API只返回脱敏拒绝原因。"""
        try:
            validate_simulation_stage(store=self.store, profile=self.profile, manifest=manifest,
                result=result, visibility=visibility, require_passed=require_passed, reuse=reuse)
        except ChipDesignError as exc:
            raise InvalidRequestError("归档仿真或完整执行身份无法复核", stage=visibility,
                                      cause_code=exc.code) from exc

    def validate_resume_simulations(self, report: WorkflowReportV2) -> None:
        """装配与EDA入口共用的base证据复核，原始来源可属于更早的真实执行run。"""
        if report.dependency_manifest is None or report.rtl is None or report.specification is None:
            raise InvalidRequestError("base缺少完整依赖身份")
        manifest = self.verify_manifest(report.dependency_manifest)
        if (manifest.rtl != report.rtl or manifest.specification != report.specification
                or manifest.rtl_bundle != report.rtl_bundle):
            raise InvalidRequestError("base报告与依赖清单来源不一致")
        if report.rtl_bundle is not None:
            if (not manifest.environment.complete or not self.environment.complete or
                    manifest.environment.comparison_payload() != self.environment.comparison_payload()):
                raise InvalidRequestError("环境未知或变化，不能复用完整工程仿真")
            current = capture_dependencies(profile=self.profile, specification=report.specification,
                rtl=report.rtl, rtl_bundle=report.rtl_bundle, options=self.options, store=self.store,
                root=self.root, environment=self.environment)
            # coverage属于后续独立执行，不改变候选公开/隐藏仿真的coverage=False条件。
            comparable = current.model_copy(update={"configuration": current.configuration.model_copy(
                update={"coverage": manifest.configuration.coverage})})
            if comparable.verification_digest != manifest.verification_digest:
                raise InvalidRequestError("规格/验证闭包或仿真条件变化，必须重跑仿真")
        for visibility in ("visible", "hidden"):
            result = report.final_stages().get(visibility)
            if result is None or result.status != "PASSED":
                raise InvalidRequestError("base仿真未通过", stage=visibility)
            self.validate_simulation_stage(result, visibility=visibility, manifest=manifest, reuse=True)

    def materialize(self, ref: ArtifactRef) -> Path:
        """把 RTL Artifact 落到 scratch 的真实文件；内容相同即复用，绝不覆盖。"""
        bundle = self.bundle_for(ref)
        if bundle is not None:
            return materialize_bundle(self.store, self.candidates_dir, bundle).entry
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
        self,
        specification: ArtifactRef,
        rtl: ArtifactRef,
        *,
        environment: EnvironmentIdentity | None = None,
    ) -> tuple[DependencyManifest, ArtifactRef]:
        """冻结当前验证资产；``environment`` 缺省用本次服务装配的身份。

        续跑重新执行使用本轮实际环境；未知仍未知，不能继承旧环境冒充本轮身份。
        """
        manifest = capture_dependencies(
            profile=self.profile,
            specification=specification,
            rtl=rtl,
            rtl_bundle=self.bundle_for(rtl),
            options=self.options,
            store=self.store,
            root=self.root,
            environment=environment or self.environment,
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
            bundle_digest=result.bundle_digest,
            report=self.stage_report(result, detail),
        )

    def read_stage(self, record: StageRecordV2) -> tuple[StageResultV2, dict[str, object]]:
        payload = json.loads(self.store.read_bytes(record.report))
        result = StageResultV2.model_validate(payload["result"])
        if (result.stage, result.attempt) != (record.stage, record.attempt) or (
            result.status != record.status or result.rtl_checksum != record.rtl_checksum
            or result.bundle_digest != record.bundle_digest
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


def prepare_resume(services: WorkflowServicesV2) -> ResumePlanV2:
    """把 base run 的规格 / RTL / 依赖清单复制进本次 run，并校验入口前置证据。

    客户端只能给 ``base_run_id + stage``；规格与 RTL 一律以 base run 的报告为准，
    因此续跑不可能偷偷换 Spec。所有失败都在装配期抛出，不进图。
    """
    resume = services.request.resume
    if resume is None:  # pragma: no cover - 调用方已判断
        raise WorkflowStateError("未声明续跑请求")
    if resume.base_run_id == services.run_id:
        raise InvalidRequestError("续跑不能引用自身 run_id", run_id=services.run_id)

    raw_report = services.store.latest(
        resume.base_run_id, f"{services.design}_v2_report"
    )
    if raw_report is None:
        raise InvalidRequestError(
            "base run 没有该设计的工作流报告，无法续跑",
            base_run_id=resume.base_run_id,
            design=services.design,
        )
    report = WorkflowReportV2.model_validate_json(services.store.read_bytes(raw_report))
    if (raw_report.kind != ArtifactKind.REPORT or raw_report.run_id != resume.base_run_id
            or report.run_id != resume.base_run_id):
        raise InvalidRequestError("base报告归属不一致，不能续跑")
    if ((report.verification_package != "legacy" or report.rtl_bundle is not None)
            and (report.parameters is None or report.rtl_bundle is None)):
        raise InvalidRequestError("base缺少完整包/参数/工程身份；保留历史查看，请新建完整run")
    if (report.verification_package != services.profile.verification_package
            or (report.parameters is not None and report.parameters != services.profile.parameter_values)):
        raise InvalidRequestError("修改验证包或参数必须新建完整run")
    if report.design != services.design:
        raise InvalidRequestError(
            "续跑的设计与 base run 不一致",
            base_design=report.design,
            design=services.design,
        )

    specification = report.specification
    base_rtl = report.rtl
    base_manifest_ref = report.dependency_manifest
    if specification is None or base_rtl is None or base_manifest_ref is None:
        raise InvalidRequestError(
            "base run 缺少续跑所需的规格 / RTL / 依赖清单，请直接新开一次运行",
            base_run_id=resume.base_run_id,
        )

    spec_ref = services.request.spec_artifact
    if spec_ref is None or not _same_artifact(spec_ref, specification):
        raise InvalidRequestError("续跑必须引用 base run 的规格 Artifact")

    # 入口之前必须有真实执行证据：不能拿“没跑过”当“已通过”。
    latest = report.final_stages()
    if resume.stage == "verify":
        lint = latest.get("lint")
        if lint is None or lint.status != "PASSED" or lint.rtl_checksum != base_rtl.checksum:
            raise InvalidRequestError(
                "base run 的 lint 未在候选 RTL 上通过，不能从 verify 续跑"
            )
    if resume.stage == "eda":
        for name in ("visible", "hidden"):
            simulation = latest.get(name)
            if (
                simulation is None
                or simulation.status != "PASSED"
                or simulation.rtl_checksum != base_rtl.checksum
            ):
                raise InvalidRequestError(
                    "base run 的仿真未在候选 RTL 上通过，不能从 eda 续跑", stage=name
                )
        selected = resume.eda_stages
        if selected is not None:
            enabled_eda = set(services.options.enabled_eda_stages())
            missing = sorted(set(selected) - enabled_eda)
            if missing:
                raise InvalidRequestError(
                    "收窄的 EDA 阶段未在本次选项里启用", stages=missing
                )
        if not (selected or services.options.enabled_eda_stages()):
            raise InvalidRequestError("eda 入口必须显式启用至少一个工具证据阶段")

    rtl_source: ArtifactRef | None = None
    if not isinstance(services.request.rtl, GeneratedRTLInput):
        rtl_source = services.request.rtl.artifact
    if rtl_source is None and resume.stage != "design":
        raise InvalidRequestError("只有 design 入口可以重新生成 RTL")
    source_bundle = services.bundle_for(rtl_source) if rtl_source is not None else None
    if report.rtl_bundle is not None and rtl_source is not None and source_bundle is None:
        raise InvalidRequestError("多文件续跑不能只继承entry，必须保留完整工程")
    overridden = (source_bundle.digest != report.rtl_bundle.digest if source_bundle is not None
                  and report.rtl_bundle is not None else source_bundle is not None or
                  (rtl_source is not None and rtl_source.checksum != base_rtl.checksum))
    if overridden and resume.stage != "design":
        raise InvalidRequestError("改写了 RTL：必须从 design 阶段续跑（lint 需要重跑）")

    base_manifest = services.read_manifest(base_manifest_ref)
    verify_dependencies(base_manifest, store=services.store, root=services.root)
    if (base_manifest.specification != specification or base_manifest.rtl != base_rtl
            or base_manifest.rtl_bundle != report.rtl_bundle
            or base_manifest.design != services.design
            or base_manifest.verification_package != services.profile.verification_package
            or base_manifest.profile_checksum != services.profile.digest()
            or (base_manifest.parameters is not None
                and base_manifest.parameters != services.profile.parameter_values)
            or ((report.verification_package != "legacy" or report.rtl_bundle is not None)
                and base_manifest.parameters != report.parameters)):
        raise InvalidRequestError("base报告与规格/候选/包/参数依赖身份不一致")
    spec = services.read_specification(specification)
    validate_specification(services.profile, spec, root=services.root)
    if resume.stage in {"verify", "eda"} and report.rtl_bundle is not None:
        names = ("lint",) if resume.stage == "verify" else ("visible", "hidden")
        for name in names:
            if latest[name].bundle_digest != report.rtl_bundle.digest:
                raise InvalidRequestError("base阶段缺少匹配的完整工程证据", stage=name)
    if resume.stage == "eda":
        services.validate_resume_simulations(report)

    # 逐字节复制规格：checksum 与语义指纹都不变，才能和 base 的验证资产对齐。
    spec_copy = services.store.put_bytes(
        run_id=services.run_id,
        name=f"{services.design}_v2_spec",
        data=services.store.read_bytes(specification),
        kind=ArtifactKind.SPEC,
        media_type=specification.media_type,
        filename=specification.filename,
    )

    rtl_copy: ArtifactRef | None = None
    bundle_copy: RTLBundle | None = None
    if rtl_source is not None:
        services.check_candidate(rtl_source, spec)
        if source_bundle is not None:
            bundle_copy = copy_bundle(services.store, services.run_id, source_bundle)
            rtl_copy = bundle_copy.entry
        else:
            rtl_copy = services.store_rtl(services.read_rtl(rtl_source))

    manifest_ref: ArtifactRef | None = None
    if rtl_copy is not None:
        _, manifest_ref = services.capture_manifest(
            spec_copy, rtl_copy
        )

    return ResumePlanV2(
        stage=resume.stage,
        base_run_id=resume.base_run_id,
        base_report=raw_report,
        base_rtl_checksum=base_rtl.checksum,
        environment=services.environment,
        specification=spec_copy,
        rtl=rtl_copy,
        dependency_manifest=manifest_ref,
        eda_stages=resume.eda_stages,
        base_bundle_digest=report.rtl_bundle.digest if report.rtl_bundle is not None else None,
        rtl_bundle=bundle_copy,
    )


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
    profile = get_design_profile(request.design, root=root_path,
                                 verification_package=request.verification_package,
                                 parameters=request.parameters)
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
        # 数据库提供方优先于 .env；replay 不读库，保持离线回放可重复。
        resolved = resolve_llm_config(env_map)
        selection = resolved.selection or build_v2_llm(dict(resolved.env), record_dir=record_dir, opener=opener)
        llm = selection.client
        if resolved.max_calls is not None:
            llm = CallBudgetLLM(
                llm,
                resolved.max_calls,
                source=resolved.source,
                model=resolved.model or _text(resolved.env, ENV_MODEL),
            )
        llm_label = selection.describe()
        if resolved.from_database:
            llm_label = f"{llm_label}；模型配置：{resolved.describe()}"

    example_dir = root_path / "examples" / request.design
    if not (example_dir / "Makefile").is_file():
        raise ConfigurationError("示例目录缺少 Makefile，无法仿真", example_dir=str(example_dir))
    resolved_store = store or StorageSettings.from_env(env_map).build_store(root_path / "artifacts")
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

    assembled = WorkflowServicesV2(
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
    if request.resume is None:
        return assembled
    # 续跑先校验原始证据；本轮执行仍使用本轮环境，不回填base身份。
    plan = prepare_resume(assembled)
    return replace(assembled, resume_plan=plan)
