"""独立 v2 请求与报告。模型只约束一致性，不把调用方填入的字段当工具证据。"""
from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, StrictInt, field_validator, model_validator

from app.errors import InvalidRequestError
from app.models.artifacts import ArtifactRef
from app.models.coverage import CoverageAssessment, CoverageMetric, CoveragePolicy
from app.models.enums import ArtifactKind, ToolStatus
from app.models.results import SourceLocation
from app.models.rtl_bundle import RTLBundle
from app.tools.eda.cdc_rdc import CdcRdcEvidence
from app.tools.eda.functional_coverage import FunctionalAssessment
from app.verification.mutation_v2.models import MutationEvidence, MutationPolicy
from app.verification.packages.catalog import VerificationPackage, select_parameters
from app.verification.packages.formal import RegisteredFormalTask
from app.verification.packages.formal import registered_formal_tasks as enhanced_formal_manifest
from app.verification.packages.scenes import SceneManifest
from app.workflow.v2.contracts import (
    DesignId,
    FrozenModel,
    Identifier,
    Sha256,
    TraceFormat,
)
from app.workflow.v2.registry import (
    DesignProfile,
    expected_test_count,
    registered_formal_tasks,
)

EdaStageName = Literal["coverage", "mutation", "formal", "synth", "schematic", "backend"]
StageName = Literal[
    "spec", "design", "lint", "visible", "debug", "hidden",
    "coverage", "mutation", "formal", "synth", "schematic", "backend",
]
StageStatus = Literal[
    "PENDING", "RUNNING", "PASSED", "FAILED", "BLOCKED", "NOT_INSTALLED",
    "LICENSE_UNAVAILABLE", "UNSUPPORTED", "ERROR", "TIMEOUT", "INTERRUPTED",
]
#: 工具证据阶段的固定执行顺序；顺序同时表示依赖（综合先于电路图与后端）。
EDA_STAGES: tuple[EdaStageName, ...] = (
    "coverage", "mutation", "formal", "synth", "schematic", "backend",
)
RunStatusV2 = Literal["PENDING", "RUNNING", "PASSED", "FAILED", "BLOCKED", "INTERRUPTED"]

#: 续跑入口阶段：用 base run 的规格复用前半段证据，只实跑这一阶段及之后。
ResumeStageV2 = Literal["design", "verify", "eda"]
RESUME_ENTRY_STAGES: tuple[ResumeStageV2, ...] = ("design", "verify", "eda")

#: 证据判读失败码：沿用 :data:`app.errors.ChipDesignError.code` 的形式（UPPER_SNAKE），
#: 不把异常文本直接存进状态。
EvidenceErrorCode = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")]


class ResumeRequestV2(FrozenModel):
    """从既有 run 续跑。

    只允许引用 run 号与入口阶段；规格、RTL、依赖清单由服务端从 base run 读出，
    客户端无法塞入任意 ArtifactRef（与 API 的输入收敛原则一致）。
    """

    base_run_id: str = Field(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", strict=True
    )
    stage: ResumeStageV2
    #: 仅 eda 入口可用：只重跑其中一部分已启用的工具证据阶段；
    #: None 表示所有已启用阶段。收窄不等于放行：选中项必须各自真实跑过。
    eda_stages: tuple[EdaStageName, ...] | None = None

    @model_validator(mode="after")
    def narrow_eda_only(self) -> Self:
        if self.eda_stages is None:
            return self
        if self.stage != "eda":
            raise ValueError("只有 eda 入口可以收窄 EDA 阶段")
        if not self.eda_stages:
            raise ValueError("收窄后的 EDA 阶段不能为空")
        if len(self.eda_stages) != len(set(self.eda_stages)):
            raise ValueError("EDA 阶段不能重复")
        if not set(self.eda_stages) <= set(EDA_STAGES):
            raise ValueError("收窄集合包含未登记的 EDA 阶段")
        return self


class ArtifactRTLInput(FrozenModel):
    kind: Literal["artifact"] = "artifact"
    artifact: ArtifactRef

    @field_validator("artifact")
    @classmethod
    def rtl_only(cls, ref: ArtifactRef) -> ArtifactRef:
        if ref.kind != ArtifactKind.RTL or ref.size_bytes == 0 or ref.size_bytes > 1024 * 1024:
            raise ValueError("RTL 输入必须是非空且不超过 1 MiB 的 RTL Artifact")
        return ref


class GeneratedRTLInput(FrozenModel):
    kind: Literal["generate"] = "generate"


class BundleRTLInput(FrozenModel):
    kind: Literal["bundle"] = "bundle"
    bundle: RTLBundle

    @property
    def artifact(self) -> ArtifactRef:
        return self.bundle.entry


RTLInput = Annotated[ArtifactRTLInput | GeneratedRTLInput | BundleRTLInput,
                     Field(discriminator="kind")]


class WorkflowOptionsV2(FrozenModel):
    seed: int = Field(default=20261112, ge=0, le=2_147_483_647, strict=True)
    timeout_s: float = Field(default=1800.0, gt=0, le=7200, allow_inf_nan=False)
    max_debug_attempts: int = Field(default=2, ge=0, le=5, strict=True)
    trace_format: TraceFormat = "none"
    assertions: bool = Field(default=False, strict=True)
    coverage: bool = Field(default=False, strict=True)
    coverage_policy: CoveragePolicy = Field(default_factory=CoveragePolicy)
    mutation: bool = Field(default=False, strict=True)
    mutation_policy: MutationPolicy = Field(default_factory=MutationPolicy)
    formal_tasks: tuple[Identifier, ...] = Field(default=(), max_length=12)
    synth: bool = Field(default=False, strict=True)
    schematic: bool = Field(default=False, strict=True)
    backend: bool = Field(default=False, strict=True)
    pdk_id: Identifier | None = None

    @model_validator(mode="after")
    def explicit_dependencies(self) -> Self:
        if not self.coverage and self.coverage_policy != CoveragePolicy():
            raise ValueError("覆盖质量政策要求显式启用 coverage 阶段")
        if not self.mutation and self.mutation_policy != MutationPolicy():
            raise ValueError("变异政策要求显式启用 mutation 阶段")
        if len(self.formal_tasks) != len(set(self.formal_tasks)):
            raise ValueError("形式任务不能重复")
        if (self.schematic or self.backend) and not self.synth:
            raise ValueError("电路图或后端必须显式启用综合")
        if self.backend and self.pdk_id is None:
            raise ValueError("后端必须选择服务端登记的 PDK ID")
        if self.pdk_id is not None and not self.synth:
            raise ValueError("PDK 配置只能用于综合或后端")
        return self

    def required_stages(self) -> tuple[StageName, ...]:
        stages: list[StageName] = ["spec", "design", "lint", "visible", "hidden"]
        optional: tuple[tuple[StageName, bool], ...] = (
            ("coverage", self.coverage),
            ("mutation", self.mutation and self.mutation_policy.mode == "required"),
            ("formal", bool(self.formal_tasks)),
            ("synth", self.synth), ("schematic", self.schematic), ("backend", self.backend),
        )
        for name, enabled in optional:
            if enabled:
                stages.append(name)
        return tuple(stages)

    def enabled_eda_stages(self) -> tuple[EdaStageName, ...]:
        enabled = set(self.required_stages())
        if self.mutation:
            enabled.add("mutation")
        return tuple(stage for stage in EDA_STAGES if stage in enabled)


def resumed_required_stages(
    options: WorkflowOptionsV2,
    stage: ResumeStageV2,
    eda_stages: tuple[EdaStageName, ...] | None = None,
) -> tuple[StageName, ...]:
    """续跑时“本次必须实跑并成功”的阶段集合。

    与 :meth:`WorkflowOptionsV2.required_stages` 的差别只在前面几段：入口之前的
    阶段证据属于 base run，不能算进本次的交付门禁（也不能被伪造成本次结果）。
    ``eda_stages`` 只对 eda 入口生效：收窄后只要求选中的工具证据阶段。
    """
    enabled = set(options.required_stages())
    optional = tuple(name for name in EDA_STAGES if name in enabled)
    if stage == "eda" and eda_stages is not None:
        selected = set(eda_stages)
        optional = tuple(name for name in EDA_STAGES if name in selected and name in enabled)
    if stage == "design":
        return ("design", "lint", "visible", "hidden", *optional)
    if stage == "verify":
        return ("visible", "hidden", *optional)
    return optional


class WorkflowRequestV2(FrozenModel):
    schema_version: Literal[2] = 2
    design: DesignId
    verification_package: VerificationPackage = "legacy"
    parameters: dict[str, StrictInt] | None = None
    requirement: str = Field(min_length=8, max_length=4000)
    rtl: RTLInput
    spec_source: Literal["registered", "artifact", "llm"] = "registered"
    spec_artifact: ArtifactRef | None = None
    llm_mode: Literal["live", "record", "replay"] | None = None
    options: WorkflowOptionsV2 = Field(default_factory=WorkflowOptionsV2)
    #: 续跑入口；非 None 时规格必须来自 base run，不能重新生成。
    resume: ResumeRequestV2 | None = None

    @field_validator("requirement")
    @classmethod
    def nonblank_requirement(cls, value: str) -> str:
        if len(value.strip()) < 8:
            raise ValueError("需求不能是空白或过短文本")
        return value

    @model_validator(mode="after")
    def specification_source(self) -> Self:
        selected = select_parameters(self.design, self.verification_package, self.parameters)
        if self.options.mutation and self.verification_package != "enhanced-v1":
            raise ValueError("独立 mutation 只允许显式选择 enhanced-v1")
        if self.options.coverage_policy.functional_required and self.verification_package == "legacy":
            raise ValueError("functional 全命中要求只适用于登记了固定 bins 的增强包")
        if isinstance(self.rtl, BundleRTLInput) and (
            self.rtl.bundle.top != self.design or self.rtl.bundle.parameters != selected
        ):
            raise ValueError("RTL工程与设计及参数契约不一致")
        if (self.spec_source == "artifact") != (self.spec_artifact is not None):
            raise ValueError("规格 Artifact 与来源必须一致")
        if self.resume is not None and (
            self.spec_source != "artifact" or self.spec_artifact is None
        ):
            raise ValueError("续跑必须引用 base run 的规格（spec_source=artifact）")
        if self.spec_artifact is not None and (
            self.spec_artifact.kind != ArtifactKind.SPEC
            or not 0 < self.spec_artifact.size_bytes <= 256 * 1024
        ):
            raise ValueError("规格必须是非空且不超过 256 KiB 的 SPEC Artifact")
        if not set(self.options.formal_tasks) <= set(registered_formal_tasks(self.design, self.verification_package)):
            raise ValueError("请求包含其他设计或未登记的形式任务")
        return self

    def validate_profile(self, profile: DesignProfile) -> None:
        if (self.design != profile.design or self.verification_package != profile.verification_package
            or select_parameters(self.design, self.verification_package, self.parameters) != profile.parameter_values):
            raise InvalidRequestError("请求设计、验证包或参数与注册表不一致")
        allowed = {task.name for task in profile.formal_tasks}
        if not set(self.options.formal_tasks) <= allowed:
            raise InvalidRequestError("请求包含未登记的形式任务")
        # 多时钟后端由后续服务返回 UNSUPPORTED；不能在此偷选第一个时钟。


class SimulationEvidenceV2(FrozenModel):
    """由确定性适配层解析 XML/ExecutionResult 后构造，不作为输入 API DTO。"""

    results_xml: ArtifactRef
    execution: ArtifactRef
    tests: int = Field(ge=1, strict=True)
    failures: int = Field(ge=0, strict=True)
    skipped: int = Field(ge=0, strict=True)
    expected_tests: int = Field(ge=1, strict=True)
    exit_code: int = Field(strict=True)
    timed_out: bool = Field(strict=True)
    suite: Identifier | None = None
    test_ids: tuple[Identifier, ...] = ()
    expected_test_ids: tuple[Identifier, ...] = ()
    run_configuration: ArtifactRef | None = None
    verification_digest: Sha256 | None = None
    bundle_digest: Sha256 | None = None
    additional_suites: tuple[SimulationEvidenceV2, ...] = Field(default=(), max_length=8)
    functional_coverage: ArtifactRef | None = None
    functional: FunctionalAssessment | None = None
    #: 测试侧记录器写出的逐周期窗口（REPORT）；缺失表示没有采样。
    failure_window: ArtifactRef | None = None
    #: CycleBench 写出的周期轨迹（REPORT）；与失败现场独立，不得互相替代。
    cycle_trace: ArtifactRef | None = None
    #: 两份证据各自的判读失败码。引用为空可能是“没文件”也可能是“有文件但读不懂”，
    #  不留这个字段就只能把前者当成后者，调试输入会给出假陈述。
    failure_window_error: EvidenceErrorCode | None = None
    cycle_trace_error: EvidenceErrorCode | None = None
    #: 真实采集到的波形（WAVEFORM）；只有 trace_format=vcd 且 runner 确实产出时才有。
    waveform: ArtifactRef | None = None

    @model_validator(mode="after")
    def consistent_counts(self) -> Self:
        suites = (self, *self.additional_suites)
        if self.additional_suites and (
            any(suite.suite is None for suite in suites)
            or len({suite.suite for suite in suites}) != len(suites)
            or any(suite.additional_suites for suite in self.additional_suites)
            or any(suite.bundle_digest != self.bundle_digest for suite in self.additional_suites)
        ):
            raise ValueError("附加suite身份重复、嵌套或绑定不同候选工程")
        if self.expected_test_ids and (
            self.suite is None or len(self.expected_test_ids) != self.expected_tests
            or len(set(self.expected_test_ids)) != self.expected_tests
            or len(self.test_ids) != self.tests or len(set(self.test_ids)) != self.tests
            or set(self.test_ids) != set(self.expected_test_ids)
        ):
            raise ValueError("仿真实际标识与登记库存不一致")
        if self.run_configuration is not None and (
            self.run_configuration.kind != ArtifactKind.REPORT
            or self.run_configuration.run_id != self.execution.run_id
        ):
            raise ValueError("仿真执行配置来源不一致")
        if self.failures + self.skipped > self.tests:
            raise ValueError("仿真计数自相矛盾")
        if self.results_xml.kind != ArtifactKind.RESULTS_XML:
            raise ValueError("仿真计数必须引用 results.xml Artifact")
        if self.execution.kind != ArtifactKind.REPORT:
            raise ValueError("仿真必须引用执行报告")
        if self.results_xml.run_id != self.execution.run_id:
            raise ValueError("XML 与执行报告必须属于同一工具调用")
        for ref, kind, label in (
            (self.failure_window, ArtifactKind.REPORT, "失败窗口"),
            (self.cycle_trace, ArtifactKind.REPORT, "周期轨迹"),
            (self.waveform, ArtifactKind.WAVEFORM, "波形"),
        ):
            if ref is None:
                continue
            if ref.kind != kind:
                raise ValueError(f"{label} Artifact 类型不符")
            if ref.run_id != self.execution.run_id:
                raise ValueError(f"{label}必须与本次执行同属一个工具调用")
        return self

    @property
    def passed(self) -> bool:
        return (
            self.exit_code == 0 and not self.timed_out and self.tests == self.expected_tests
            and self.failures == 0 and self.skipped == 0
            and all(suite.passed for suite in self.additional_suites)
        )

    @property
    def total_tests(self) -> int:
        return self.tests + sum(suite.tests for suite in self.additional_suites)

    @property
    def total_failures(self) -> int:
        return self.failures + sum(suite.failures for suite in self.additional_suites)


class CoverageSuiteEvidence(FrozenModel):
    """每条登记公开 suite 都保留，即使没有可判读 XML 或覆盖转换失败。"""

    suite: Identifier
    expected_tests: int = Field(ge=1, strict=True)
    expected_test_ids: tuple[Identifier, ...] = ()
    status: StageStatus
    reason_code: Identifier | None = None
    simulation: SimulationEvidenceV2 | None = None
    measurement_status: Literal["unknown", "evaluated"] = "unknown"
    line: CoverageMetric | None = None
    toggle: CoverageMetric | None = None
    report: ArtifactRef | None = None
    artifacts: tuple[ArtifactRef, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.simulation is not None and (
            self.simulation.suite != self.suite or self.simulation.expected_tests != self.expected_tests
            or self.simulation.expected_test_ids != self.expected_test_ids or self.simulation.additional_suites
        ):
            raise ValueError("覆盖 suite 的真实仿真与登记身份不一致")
        if self.status == "PASSED" and (self.simulation is None or not self.simulation.passed):
            raise ValueError("覆盖 suite 执行成功必须有完整可信 XML")
        if self.measurement_status == "evaluated":
            if self.report is None or self.report.kind != ArtifactKind.REPORT or any(
                metric is None or metric.total == 0 for metric in (self.line, self.toggle)
            ):
                raise ValueError("已解析覆盖指标必须有真实报告及非零分母")
        elif any(value is not None for value in (self.line, self.toggle, self.report)):
            raise ValueError("不可判读覆盖报告不能携带推测指标")
        return self


class CoverageEvidenceV2(FrozenModel):
    """一次覆盖率运行的计数与工具报告；覆盖率数值本身不是质量门槛。"""

    kind: Literal["coverage"] = "coverage"
    schema_version: Literal[2, 3] = 2
    results_xml: ArtifactRef | None = None
    execution: ArtifactRef | None = None
    line: CoverageMetric | None = None
    toggle: CoverageMetric | None = None
    tests: int = Field(ge=0, strict=True)
    failures: int = Field(ge=0, strict=True)
    skipped: int = Field(ge=0, strict=True)
    expected_tests: int = Field(ge=1, strict=True)
    exit_code: int = Field(strict=True)
    timed_out: bool = Field(strict=True)

    execution_passed: bool | None = None
    policy: CoveragePolicy = Field(default_factory=CoveragePolicy)
    quality: CoverageAssessment | None = None
    suites: tuple[CoverageSuiteEvidence, ...] = Field(default=(), max_length=9)
    bundle_digest: Sha256 | None = None
    verification_digest: Sha256 | None = None

    @property
    def gate_passed(self) -> bool:
        execution_passed = self.passed if self.schema_version == 2 else self.execution_passed is True
        quality_passed = self.policy.mode != "required" or (
            self.quality is not None and self.quality.status == "evaluated" and self.quality.passed is True
        )
        return execution_passed and quality_passed

    @model_validator(mode="after")
    def consistent_run(self) -> Self:
        if self.schema_version == 2:
            if self.tests < 1 or any(
                value is None for value in (self.results_xml, self.execution, self.line, self.toggle)
            ):
                raise ValueError("旧覆盖证据仍要求 XML、执行报告及完整指标")
            if (
                self.suites
                or self.execution_passed is not None
                or self.quality is not None
                or self.policy != CoveragePolicy()
            ):
                raise ValueError("新覆盖质量身份必须使用显式证据版本3")
        else:
            if not self.suites or len({suite.suite for suite in self.suites}) != len(self.suites):
                raise ValueError("新覆盖证据必须完整保留唯一 suite 清单")
            execution_passed = all(suite.status == "PASSED" and suite.simulation is not None
                                   and suite.simulation.passed for suite in self.suites)
            if self.execution_passed != execution_passed:
                raise ValueError("覆盖执行聚合不能掩盖失败或缺失 suite")
            primary = self.suites[0]
            sim = primary.simulation
            expected = (None, None, 0, 0, 0, primary.expected_tests, -1, False) if sim is None else (
                sim.results_xml, sim.execution, sim.tests, sim.failures, sim.skipped,
                sim.expected_tests, sim.exit_code, sim.timed_out,
            )
            if (self.results_xml, self.execution, self.tests, self.failures, self.skipped,
                self.expected_tests, self.exit_code, self.timed_out) != expected:
                raise ValueError("覆盖主 suite 兼容字段不能合成或替换真实计数")
            if (self.line, self.toggle) != (primary.line, primary.toggle):
                raise ValueError("覆盖主 suite 指标与真实来源不一致")
            for suite in self.suites:
                if suite.simulation is not None and (
                    suite.simulation.bundle_digest != self.bundle_digest
                    or suite.simulation.verification_digest != self.verification_digest
                ):
                    raise ValueError("覆盖 suite 绑定了不同候选或验证依赖")
            if self.quality is None or self.quality.policy != self.policy:
                raise ValueError("新覆盖质量必须保留显式政策及评估状态")
            if self.quality.status == "evaluated" and (
                any(suite.measurement_status != "evaluated" for suite in self.suites)
                or self.policy.thresholds is not None and len(self.quality.metric_checks) != len(self.suites)
            ):
                raise ValueError("覆盖质量不能略过未解析或未评估的 suite")
            if self.quality.status == "evaluated":
                for suite, check in zip(self.suites, self.quality.metric_checks, strict=False):
                    line_pass = (
                        None if check.thresholds.line_min is None
                        else suite.line.percent >= check.thresholds.line_min
                    )
                    toggle_pass = (
                        None if check.thresholds.toggle_min is None
                        else suite.toggle.percent >= check.thresholds.toggle_min
                    )
                    if (check.line_pass, check.toggle_pass, check.passed) != (
                        line_pass, toggle_pass, line_pass is not False and toggle_pass is not False,
                    ):
                        raise ValueError("覆盖阈值结论必须匹配对应 suite 的真实指标")
                if self.policy.functional_required:
                    functional = None if sim is None else sim.functional
                    if functional is None or functional.status != "evaluated" or functional.mandatory_total <= 0:
                        raise ValueError("functional 质量不能从测试通过或空分母推算")
                    if self.quality.functional_pass != (functional.hit == functional.mandatory_total):
                        raise ValueError("functional 全命中结论与固定分母不一致")
        if (self.results_xml is None) != (self.execution is None):
            raise ValueError("覆盖 XML 与执行报告必须共同存在")
        if self.failures + self.skipped > self.tests:
            raise ValueError("覆盖率运行计数自相矛盾")
        if self.results_xml is not None and self.execution is not None:
            if self.results_xml.kind != ArtifactKind.RESULTS_XML:
                raise ValueError("覆盖率必须引用 results.xml Artifact")
            if self.execution.kind != ArtifactKind.REPORT:
                raise ValueError("覆盖率必须引用执行报告")
            if self.results_xml.run_id != self.execution.run_id:
                raise ValueError("覆盖率 XML 与执行报告必须属于同一工具调用")
        return self

    @property
    def passed(self) -> bool:
        return (
            self.exit_code == 0 and not self.timed_out and self.tests == self.expected_tests
            and self.failures == 0 and self.skipped == 0
        )


class FormalTaskEvidenceV2(FrozenModel):
    """单个 SBY 任务的原生结果与产物；工具不可用时不得伪造 status。"""

    schema_version: Literal[1, 2] = 1
    task_manifest: RegisteredFormalTask | None = None
    manifest_artifact: ArtifactRef | None = None
    bundle_digest: Sha256 | None = None
    verification_digest: Sha256 | None = None
    specification_digest: Sha256 | None = None
    cover_hits: tuple[Identifier, ...] = ()
    signoff: Literal[False] = False
    task: Identifier
    mode: Literal["bmc", "prove", "cover"]
    depth: int = Field(gt=0, strict=True)
    tool_status: ToolStatus
    status: Literal["PASS", "FAIL", "UNKNOWN", "ERROR"] | None = None
    rtl: ArtifactRef
    report: ArtifactRef
    status_file: ArtifactRef | None = None
    archive: ArtifactRef | None = None
    assertion_check: ArtifactRef | None = None
    engine_logs: tuple[ArtifactRef, ...] = Field(default=(), max_length=16)
    traces: tuple[ArtifactRef, ...] = Field(default=(), max_length=16)
    assertions: int | None = Field(default=None, ge=0, strict=True)
    covers: int | None = Field(default=None, ge=0, strict=True)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.rtl.kind != ArtifactKind.RTL:
            raise ValueError("形式证据必须绑定 RTL Artifact")
        if self.report.kind != ArtifactKind.REPORT:
            raise ValueError("形式证据必须引用归档报告")
        for ref in (self.status_file, self.archive, self.assertion_check):
            if ref is not None and ref.kind != ArtifactKind.FORMAL:
                raise ValueError("形式证据只能引用 FORMAL Artifact")
        if any(ref.kind != ArtifactKind.LOG for ref in self.engine_logs):
            raise ValueError("形式引擎日志必须是 LOG Artifact")
        if any(ref.kind != ArtifactKind.WAVEFORM for ref in self.traces):
            raise ValueError("形式反例必须是 WAVEFORM Artifact")
        if self.tool_status is ToolStatus.OK and self.status is None:
            raise ValueError("工具可用时形式任务必须有原生 status")
        if self.tool_status is not ToolStatus.OK and self.status is not None:
            raise ValueError("工具不可用时不能声称形式结论")
        if self.schema_version == 2:
            task = self.task_manifest
            if (task is None or self.bundle_digest is None or self.verification_digest is None
                    or self.specification_digest is None or self.manifest_artifact is None):
                raise ValueError("新版形式证据必须保留任务与完整执行身份")
            registered = {item.id: item for item in enhanced_formal_manifest(task.design, task.parameters)}
            if registered.get(self.task) != task or (self.mode, self.depth) != (task.mode, task.depth):
                raise ValueError("形式证据不能改登记深度、模式、参数或属性范围")
            expected = {item.name for item in task.properties if item.kind == "cover"}
            if len(set(self.cover_hits)) != len(self.cover_hits) or not set(self.cover_hits) <= expected:
                raise ValueError("cover 命中必须是唯一登记属性")
            if self.status == "PASS":
                if self.status_file is None or self.assertion_check is None or not self.engine_logs:
                    raise ValueError("形式 PASS 必须有原生状态、日志和库存")
                if (self.assertions, self.covers) != (
                    sum(item.kind == "assert" for item in task.properties), len(expected),
                ) or (task.mode == "cover" and set(self.cover_hits) != expected):
                    raise ValueError("形式 PASS 必须核对完整属性与真实 cover 命中")
        return self


class FormalEvidenceV2(FrozenModel):
    kind: Literal["formal"] = "formal"
    isolation: Literal["none", "docker"]
    environment: ArtifactRef | None = None
    tasks: tuple[FormalTaskEvidenceV2, ...] = Field(min_length=1, max_length=12)
    simulation_pass: Literal[False] = False

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if len({task.task for task in self.tasks}) != len(self.tasks):
            raise ValueError("形式证据任务重复")
        if self.environment is not None and self.environment.kind != ArtifactKind.ENVIRONMENT:
            raise ValueError("形式环境必须是 ENVIRONMENT Artifact")
        return self

    @property
    def passed(self) -> bool:
        return all(
            task.tool_status is ToolStatus.OK and task.status == "PASS" for task in self.tasks
        )


class SynthEvidenceV2(FrozenModel):
    """Yosys stat 报告与网表；面积与 cell 数只来自工具输出。"""

    kind: Literal["synth"] = "synth"
    cdc_rdc: CdcRdcEvidence | None = None
    tool: str = Field(min_length=1, max_length=32)
    top: Identifier
    tool_status: Literal["OK", "NOT_INSTALLED", "UNSUPPORTED", "ERROR", "TIMEOUT"]
    isolation: Literal["none", "docker"]
    cells: int | None = Field(default=None, ge=0, strict=True)
    cell_types: dict[str, int] = Field(default_factory=dict)
    area: float | None = Field(default=None, ge=0)
    area_unit: str | None = None
    liberty: ArtifactRef | None = None
    netlist: ArtifactRef | None = None
    netlist_verilog: ArtifactRef | None = None
    report: ArtifactRef
    environment: ArtifactRef | None = None
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.report.kind != ArtifactKind.REPORT:
            raise ValueError("综合证据必须引用归档报告")
        for ref in (self.liberty, self.netlist, self.netlist_verilog):
            if ref is not None and ref.kind != ArtifactKind.BACKEND:
                raise ValueError("综合产物只能是 BACKEND Artifact")
        if self.environment is not None and self.environment.kind != ArtifactKind.ENVIRONMENT:
            raise ValueError("综合环境必须是 ENVIRONMENT Artifact")
        if self.cdc_rdc is not None:
            cdc = self.cdc_rdc
            if cdc.synthesis_report != self.report or cdc.design != self.top:
                raise ValueError("结构报告与实际综合来源不一致")
            if cdc.netlist is not None and cdc.netlist != self.netlist:
                raise ValueError("结构报告不能借用其他综合网表")
            if cdc.status in {"CHECKED", "FAILED"} and self.tool_status != "OK":
                raise ValueError("综合未成功不能产生结构结论")
        if self.tool_status == "OK":
            if self.cells is None or self.netlist is None:
                raise ValueError("综合成功必须带 cell 统计与 JSON 网表")
            if sum(self.cell_types.values()) != self.cells:
                raise ValueError("cell 分类明细与总数不一致")
        return self


class SchematicEvidenceV2(FrozenModel):
    kind: Literal["schematic"] = "schematic"
    isolation: Literal["none", "docker"]
    cells: int | None = Field(default=None, ge=0, strict=True)
    connection_bits: int | None = Field(default=None, ge=0, strict=True)
    svg: ArtifactRef
    netlist: ArtifactRef
    execution: ArtifactRef | None = None
    report: ArtifactRef
    simulation_pass: Literal[False] = False

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.svg.kind != ArtifactKind.BACKEND or self.netlist.kind != ArtifactKind.BACKEND:
            raise ValueError("电路图必须引用 BACKEND 产物")
        if self.report.kind != ArtifactKind.REPORT:
            raise ValueError("电路图证据必须引用归档报告")
        if self.execution is not None and self.execution.kind != ArtifactKind.REPORT:
            raise ValueError("电路图执行记录必须是 REPORT Artifact")
        return self


class BackendEvidenceV2(FrozenModel):
    """演示级后端指标；drc/timing 范围显式标出，不能冒充签核。"""

    kind: Literal["backend"] = "backend"
    pdk: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_.-]*$")
    tool_status: Literal["OK", "NOT_INSTALLED", "UNSUPPORTED", "ERROR", "TIMEOUT"]
    isolation: Literal["none", "docker"]
    flow_steps: tuple[str, ...] = ()
    area_um2: float | None = Field(default=None, ge=0)
    wns_ns: float | None = None
    drc_violations: int | None = Field(default=None, ge=0, strict=True)
    drc_scope: Literal["detailed_router_only"] = "detailed_router_only"
    timing_scope: Literal["single_corner_global_route_estimate"] = (
        "single_corner_global_route_estimate"
    )
    report: ArtifactRef
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.report.kind != ArtifactKind.REPORT:
            raise ValueError("后端证据必须引用归档报告")
        if len(set(self.flow_steps)) != len(self.flow_steps):
            raise ValueError("后端步骤不能重复")
        if self.tool_status == "OK":
            if not self.flow_steps or self.area_um2 is None or self.wns_ns is None:
                raise ValueError("后端成功必须带完成步骤与真实指标")
            if self.drc_violations is None:
                raise ValueError("后端成功必须带布线器 DRC 计数")
        return self


EdaEvidenceV2 = Annotated[
    CoverageEvidenceV2 | FormalEvidenceV2 | SynthEvidenceV2 | SchematicEvidenceV2
    | BackendEvidenceV2 | MutationEvidence,
    Field(discriminator="kind"),
]


class StageResultV2(FrozenModel):
    stage: StageName
    status: StageStatus
    attempt: int = Field(default=0, ge=0, le=5, strict=True)
    rtl_checksum: Sha256 | None = None
    bundle_digest: Sha256 | None = None
    reason_code: Identifier | None = None
    artifacts: tuple[ArtifactRef, ...] = Field(default=(), max_length=64)
    source_locations: tuple[SourceLocation, ...] = Field(default=(), max_length=64)
    simulation: SimulationEvidenceV2 | None = None
    formal_tasks: tuple[Identifier, ...] = Field(default=(), max_length=12)
    eda: EdaEvidenceV2 | None = None

    @model_validator(mode="after")
    def evidence_required(self) -> Self:
        for location in self.source_locations:
            if (
                self.stage != "lint"
                or location.bundle_digest != self.bundle_digest
                or location.evidence not in self.artifacts
            ):
                raise ValueError("工具定位必须属于本lint阶段的完整工程和日志证据")
        if self.simulation is not None and self.stage not in {"visible", "hidden"}:
            raise ValueError("非仿真阶段不能携带仿真结论")
        if self.stage != "formal" and self.formal_tasks:
            raise ValueError("只有形式阶段可以登记形式任务")
        if len(self.formal_tasks) != len(set(self.formal_tasks)):
            raise ValueError("形式报告任务不能重复")
        if self.eda is not None:
            if self.stage not in EDA_STAGES:
                raise ValueError("非 EDA 阶段不能携带工具证据")
            if self.eda.kind != self.stage:
                raise ValueError("EDA 证据类型与阶段不一致")
        if self.status == "PASSED":
            if self.stage != "spec" and self.rtl_checksum is None:
                raise ValueError("成功阶段必须绑定候选 RTL checksum")
            if self.stage in {"visible", "hidden"}:
                if self.simulation is None or not self.simulation.passed:
                    raise ValueError("仿真成功需要 XML 计数与执行状态同时满足")
            elif not self.artifacts:
                raise ValueError("成功阶段必须保留产物或证据引用")
            if self.stage == "formal" and not self.formal_tasks:
                raise ValueError("形式成功必须指明实际执行任务")
            if self.stage in EDA_STAGES and self.eda is None:
                raise ValueError("EDA 成功阶段必须携带结构化工具证据")
            if (
                self.stage == "coverage"
                and self.eda is not None
                and self.eda.schema_version == 3
                and not self.eda.gate_passed
            ):
                raise ValueError("新覆盖阶段成功必须满足独立执行门禁及已启用质量门禁")
            if self.stage == "mutation" and self.eda is not None and not self.eda.gate_passed:
                raise ValueError("变异阶段成功必须有完整控制、八条判读及显式 required 质量门禁")
            if self.stage == "formal" and self.eda is not None and not self.eda.passed:
                raise ValueError("形式阶段成功必须来自全部登记任务的原生 PASS")
        return self


class ResumedFromV2(FrozenModel):
    """续跑溯源：本次报告从哪里接上、RTL 是否被替换。

    ``base_report`` 指 base run 的报告（跳 run 引用），只用于留痕与对比；
    它**不**参与本次的交付门禁——不能拿上一次的 PASS 顶替本次证据。
    """

    base_run_id: str = Field(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", strict=True
    )
    stage: ResumeStageV2
    base_report: ArtifactRef
    base_rtl_checksum: Sha256
    base_bundle_digest: Sha256 | None = None
    rtl_overridden: bool = Field(strict=True)
    #: eda 入口收窄后实际要求实跑的工具证据阶段；None 表示全部已启用阶段。
    eda_stages: tuple[EdaStageName, ...] | None = None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.base_report.kind != ArtifactKind.REPORT:
            raise ValueError("续跑溯源必须引用 base run 的报告 Artifact")
        if self.base_report.run_id != self.base_run_id:
            raise ValueError("base 报告不属于声明的 base run")
        if self.stage != "design" and self.rtl_overridden:
            raise ValueError("非 design 入口不允许改写 RTL（改了必须重跑 lint）")
        if self.eda_stages is not None and self.stage != "eda":
            raise ValueError("只有 eda 入口可以收窄 EDA 阶段")
        return self


class WorkflowReportV2(FrozenModel):
    schema_version: Literal[2] = 2
    run_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    design: DesignId
    status: RunStatusV2
    simulation_status: Literal["PASSED", "FAILED", "UNKNOWN"] = "UNKNOWN"
    signoff: Literal[False] = False
    verification_package: VerificationPackage = "legacy"
    parameters: dict[str, StrictInt] | None = None
    rtl_bundle: RTLBundle | None = None
    scene_matrix: SceneManifest | None = None
    scene_manifest: ArtifactRef | None = None
    options: WorkflowOptionsV2
    request: ArtifactRef
    specification: ArtifactRef | None = None
    rtl: ArtifactRef | None = None
    dependency_manifest: ArtifactRef | None = None
    stages: tuple[StageResultV2, ...] = Field(default=(), max_length=72)
    #: 非 None 表示这是一次续跑：``stages`` 只含本次实跑的阶段。
    resumed_from: ResumedFromV2 | None = None

    @property
    def partial(self) -> bool:
        """是否只覆盖了部分阶段（前面几段沿用 base run 的证据）。"""
        return self.resumed_from is not None

    def final_stages(self) -> dict[str, StageResultV2]:
        latest: dict[str, StageResultV2] = {}
        for result in self.stages:
            if result.stage not in latest or result.attempt > latest[result.stage].attempt:
                latest[result.stage] = result
        return latest

    def _derive_simulation_status(self) -> Literal["PASSED", "FAILED", "UNKNOWN"]:
        latest = self.final_stages()
        selected = [latest.get("visible"), latest.get("hidden")]
        if self.rtl is None:
            return "UNKNOWN"
        if self.rtl_bundle is not None and any(
            result is None or result.bundle_digest != self.rtl_bundle.digest for result in selected
        ):
            return "UNKNOWN"
        if any(result is not None and result.status == "FAILED"
               and result.rtl_checksum == self.rtl.checksum for result in selected):
            return "FAILED"
        if all(result is not None and result.status == "PASSED"
               and result.rtl_checksum == self.rtl.checksum for result in selected):
            return "PASSED"
        return "UNKNOWN"

    @model_validator(mode="after")
    def delivery_gate(self) -> Self:
        selected_parameters = select_parameters(self.design, self.verification_package, self.parameters)
        if self.rtl_bundle is not None and (
            self.rtl is None or self.rtl_bundle.entry != self.rtl
            or self.rtl_bundle.top != self.design or self.rtl_bundle.parameters != selected_parameters
        ):
            raise ValueError("报告RTL工程与entry及契约不一致")
        if (self.scene_matrix is None) != (self.scene_manifest is None):
            raise ValueError("矩阵快照与真实来源引用必须共同存在")
        if self.scene_matrix is not None:
            if (
                self.scene_matrix.design != self.design
                or self.scene_matrix.verification_package != self.verification_package
            ):
                raise ValueError("矩阵快照不属于报告规格或验证包")
            self.scene_matrix.check_parameters(selected_parameters)
            if self.scene_manifest is not None and self.scene_manifest.kind != ArtifactKind.REPORT:
                raise ValueError("矩阵快照必须引用归档报告")
        keys = [(stage.stage, stage.attempt) for stage in self.stages]
        if len(keys) != len(set(keys)):
            raise ValueError("阶段与轮次不能重复")
        if self.resumed_from is not None:
            if self.resumed_from.base_run_id == self.run_id:
                raise ValueError("续跑不能引用自身")
            if self.rtl is not None:
                same_rtl = (
                    self.resumed_from.base_bundle_digest == self.rtl_bundle.digest
                    if self.rtl_bundle is not None
                    else self.resumed_from.base_rtl_checksum == self.rtl.checksum
                )
                if self.resumed_from.rtl_overridden == same_rtl:
                    raise ValueError("rtl_overridden 与 RTL 摘要不一致")
            if self.resumed_from.stage == "eda" and not (
                self.resumed_from.eda_stages or self.options.enabled_eda_stages()
            ):
                raise ValueError("eda 入口必须显式启用至少一个工具证据阶段")
        for ref, kind in (
            (self.request, ArtifactKind.REPORT), (self.specification, ArtifactKind.SPEC),
            (self.rtl, ArtifactKind.RTL), (self.dependency_manifest, ArtifactKind.REPORT),
        ):
            if ref is not None and ref.kind != kind:
                raise ValueError("工作流 Artifact 类型错配")
        for stage in self.stages:
            if stage.simulation is not None and stage.simulation.expected_tests != (
                expected_test_count(self.design, stage.stage, self.verification_package)
            ):
                raise ValueError("仿真预期计数与注册表不一致")
            if stage.simulation is not None and self.verification_package == "enhanced-v1":
                from app.verification.packages.catalog import DEFAULT_PARAMETERS, PRIVATE_SCENES, PUBLIC_SCENES
                evidence = stage.simulation
                primary_ids = (
                    tuple(f"test_{name}" for name in PUBLIC_SCENES)
                    if stage.stage == "visible"
                    else PRIVATE_SCENES
                )
                expected_suffix = "test" if stage.stage == "visible" else "hidden_test"
                if (evidence.suite != f"{self.design}_enhanced_{expected_suffix}"
                        or evidence.expected_test_ids != primary_ids):
                    raise ValueError("增强报告缺少登记 suite 与实际 test 库存")
                if (
                    evidence.bundle_digest is None
                    or evidence.verification_digest is None
                    or evidence.run_configuration is None
                ):
                    raise ValueError("增强仿真缺少完整工程、验证依赖或实际执行配置身份")
                extras = stage.simulation.additional_suites
                expected_extra = 1 if selected_parameters == DEFAULT_PARAMETERS[self.design] else 0
                if len(extras) != expected_extra or any(
                    suite.expected_tests != expected_test_count(self.design, stage.stage)
                    for suite in extras
                ):
                    raise ValueError("增强验证不能漏跑或借用其他配置的基线suite")
            if stage.attempt > self.options.max_debug_attempts:
                raise ValueError("阶段轮次超过请求预算")
            if stage.stage == "coverage" and stage.eda is not None and (
                stage.eda.expected_tests != expected_test_count(self.design, "visible", self.verification_package)
            ):
                raise ValueError("覆盖率预期计数与公开测试台不一致")
            if stage.stage == "coverage" and stage.eda is not None:
                coverage = stage.eda
                if coverage.schema_version == 3:
                    if coverage.policy != self.options.coverage_policy:
                        raise ValueError("覆盖证据政策与实际请求不一致")
                    if self.rtl_bundle is not None and coverage.bundle_digest != self.rtl_bundle.digest:
                        raise ValueError("覆盖证据绑定的完整工程不匹配")
                    expected_suites = 1
                    if self.verification_package == "enhanced-v1":
                        from app.verification.packages.catalog import DEFAULT_PARAMETERS, PUBLIC_SCENES
                        expected_suites += int(selected_parameters == DEFAULT_PARAMETERS[self.design])
                        expected_primary = tuple(f"test_{name}" for name in PUBLIC_SCENES)
                        if (
                            coverage.suites[0].suite != f"{self.design}_enhanced_test"
                            or coverage.suites[0].expected_test_ids != expected_primary
                        ):
                            raise ValueError("增强覆盖缺少登记主 suite 库存")
                        if any(
                            suite.expected_tests != expected_test_count(self.design, "visible")
                            for suite in coverage.suites[1:]
                        ):
                            raise ValueError("增强覆盖额外 suite 计数不属于当前配置")
                    if len(coverage.suites) != expected_suites:
                        raise ValueError("覆盖率未保留全部登记公开 suite")
                elif self.options.coverage_policy != CoveragePolicy():
                    raise ValueError("历史覆盖证据不能冒充新质量政策已评估")
            if stage.stage == "mutation" and stage.eda is not None:
                mutation = stage.eda
                if not self.options.mutation or self.verification_package != "enhanced-v1":
                    raise ValueError("变异证据只能属于显式启用的增强评估")
                if (mutation.design != self.design or mutation.parameters != selected_parameters
                        or mutation.policy != self.options.mutation_policy or self.rtl_bundle is None
                        or mutation.bundle_digest != self.rtl_bundle.digest):
                    raise ValueError("变异证据与包/参数/候选/政策不一致")
                from app.verification.mutation_v2.catalog import registered_plan
                plan = registered_plan(self.design, selected_parameters)
                if mutation.plan_digest != plan.digest or tuple(
                    (item.id, item.category, item.scene) for item in mutation.entries
                ) != tuple((item.id, item.category, item.scene) for item in plan.transforms):
                    raise ValueError("变异结果不能删改登记库存或场景")
            if stage.stage == "formal" and stage.eda is not None and (
                {task.task for task in stage.eda.tasks} != set(stage.formal_tasks)
            ):
                raise ValueError("形式证据任务与阶段登记不一致")
            if stage.stage == "formal" and stage.eda is not None and self.verification_package == "enhanced-v1":
                manifest = {item.id: item for item in enhanced_formal_manifest(self.design, selected_parameters)}
                if any(task.schema_version != 2 or task.task_manifest != manifest.get(task.task)
                       or self.rtl_bundle is None or task.bundle_digest != self.rtl_bundle.digest
                       for task in stage.eda.tasks):
                    raise ValueError("增强形式证据不能复用旧任务范围或其他参数/工程结论")
            if stage.stage == "synth" and isinstance(stage.eda, SynthEvidenceV2) and stage.eda.cdc_rdc is not None:
                cdc = stage.eda.cdc_rdc
                if (cdc.design != self.design or cdc.verification_package != self.verification_package
                        or cdc.parameters != selected_parameters
                        or cdc.bundle_digest != (None if self.rtl_bundle is None else self.rtl_bundle.digest)):
                    raise ValueError("CDC/RDC 范围报告必须属于当前包/参数/完整候选")
        object.__setattr__(self, "simulation_status", self._derive_simulation_status())
        if not set(self.options.formal_tasks) <= set(registered_formal_tasks(self.design, self.verification_package)):
            raise ValueError("报告请求了未登记的形式任务")
        if self.status == "PASSED":
            if any(ref is None for ref in (self.specification, self.rtl, self.dependency_manifest)):
                raise ValueError("成功交付缺少规格、RTL 或依赖清单")
            latest = self.final_stages()
            required = (
                self.options.required_stages()
                if self.resumed_from is None
                else resumed_required_stages(
                    self.options, self.resumed_from.stage, self.resumed_from.eda_stages
                )
            )
            for name in required:
                result = latest.get(name)
                if result is None or result.status != "PASSED":
                    raise ValueError("请求阶段缺失或未成功，不能交付成功")
                if name != "spec" and result.rtl_checksum != self.rtl.checksum:
                    raise ValueError("不能拼接不同候选 RTL 的成功阶段")
                if name != "spec" and self.rtl_bundle is not None and result.bundle_digest != self.rtl_bundle.digest:
                    raise ValueError("不能拼接不同完整RTL工程的成功阶段")
                if name in EDA_STAGES and result.eda is None:
                    raise ValueError("EDA 阶段成功缺少工具证据")
            if self.options.formal_tasks and "formal" in required:
                formal = latest.get("formal")
                if formal is None or set(formal.formal_tasks) != set(
                    self.options.formal_tasks
                ):
                    raise ValueError("形式报告没有覆盖全部请求任务")
            if {"visible", "hidden"} & set(required) and self.simulation_status != "PASSED":
                raise ValueError("其他工具结论不能代替公开与隐藏仿真")
        return self
