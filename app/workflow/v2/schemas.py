"""独立 v2 请求与报告。模型只约束一致性，不把调用方填入的字段当工具证据。"""
from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from app.errors import InvalidRequestError
from app.models.artifacts import ArtifactRef
from app.models.coverage import CoverageMetric
from app.models.enums import ArtifactKind, ToolStatus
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

EdaStageName = Literal["coverage", "formal", "synth", "schematic", "backend"]
StageName = Literal[
    "spec", "design", "lint", "visible", "debug", "hidden",
    "coverage", "formal", "synth", "schematic", "backend",
]
StageStatus = Literal[
    "PENDING", "RUNNING", "PASSED", "FAILED", "BLOCKED", "NOT_INSTALLED",
    "LICENSE_UNAVAILABLE", "UNSUPPORTED", "ERROR", "TIMEOUT", "INTERRUPTED",
]
#: 工具证据阶段的固定执行顺序；顺序同时表示依赖（综合先于电路图与后端）。
EDA_STAGES: tuple[EdaStageName, ...] = (
    "coverage", "formal", "synth", "schematic", "backend",
)
RunStatusV2 = Literal["PENDING", "RUNNING", "PASSED", "FAILED", "BLOCKED", "INTERRUPTED"]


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


RTLInput = Annotated[ArtifactRTLInput | GeneratedRTLInput, Field(discriminator="kind")]


class WorkflowOptionsV2(FrozenModel):
    seed: int = Field(default=20261112, ge=0, le=2_147_483_647, strict=True)
    timeout_s: float = Field(default=1800.0, gt=0, le=7200, allow_inf_nan=False)
    max_debug_attempts: int = Field(default=2, ge=0, le=5, strict=True)
    trace_format: TraceFormat = "none"
    assertions: bool = Field(default=False, strict=True)
    coverage: bool = Field(default=False, strict=True)
    formal_tasks: tuple[Identifier, ...] = Field(default=(), max_length=3)
    synth: bool = Field(default=False, strict=True)
    schematic: bool = Field(default=False, strict=True)
    backend: bool = Field(default=False, strict=True)
    pdk_id: Identifier | None = None

    @model_validator(mode="after")
    def explicit_dependencies(self) -> Self:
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
            ("coverage", self.coverage), ("formal", bool(self.formal_tasks)),
            ("synth", self.synth), ("schematic", self.schematic), ("backend", self.backend),
        )
        for name, enabled in optional:
            if enabled:
                stages.append(name)
        return tuple(stages)


class WorkflowRequestV2(FrozenModel):
    schema_version: Literal[2] = 2
    design: DesignId
    requirement: str = Field(min_length=8, max_length=4000)
    rtl: RTLInput
    spec_source: Literal["registered", "artifact", "llm"] = "registered"
    spec_artifact: ArtifactRef | None = None
    llm_mode: Literal["live", "record", "replay"] | None = None
    options: WorkflowOptionsV2 = Field(default_factory=WorkflowOptionsV2)

    @field_validator("requirement")
    @classmethod
    def nonblank_requirement(cls, value: str) -> str:
        if len(value.strip()) < 8:
            raise ValueError("需求不能是空白或过短文本")
        return value

    @model_validator(mode="after")
    def specification_source(self) -> Self:
        if (self.spec_source == "artifact") != (self.spec_artifact is not None):
            raise ValueError("规格 Artifact 与来源必须一致")
        if self.spec_artifact is not None and (
            self.spec_artifact.kind != ArtifactKind.SPEC
            or not 0 < self.spec_artifact.size_bytes <= 256 * 1024
        ):
            raise ValueError("规格必须是非空且不超过 256 KiB 的 SPEC Artifact")
        if not set(self.options.formal_tasks) <= set(registered_formal_tasks(self.design)):
            raise ValueError("请求包含其他设计或未登记的形式任务")
        return self

    def validate_profile(self, profile: DesignProfile) -> None:
        if self.design != profile.design:
            raise InvalidRequestError("请求设计与注册表不一致")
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
    #: 测试侧记录器写出的逐周期窗口（REPORT）；缺失表示没有采样。
    failure_window: ArtifactRef | None = None
    #: 真实采集到的波形（WAVEFORM）；只有 trace_format=vcd 且 runner 确实产出时才有。
    waveform: ArtifactRef | None = None

    @model_validator(mode="after")
    def consistent_counts(self) -> Self:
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
        )


class CoverageEvidenceV2(FrozenModel):
    """一次覆盖率运行的计数与工具报告；覆盖率数值本身不是质量门槛。"""

    kind: Literal["coverage"] = "coverage"
    results_xml: ArtifactRef
    execution: ArtifactRef
    line: CoverageMetric
    toggle: CoverageMetric
    tests: int = Field(ge=1, strict=True)
    failures: int = Field(ge=0, strict=True)
    skipped: int = Field(ge=0, strict=True)
    expected_tests: int = Field(ge=1, strict=True)
    exit_code: int = Field(strict=True)
    timed_out: bool = Field(strict=True)

    @model_validator(mode="after")
    def consistent_run(self) -> Self:
        if self.failures + self.skipped > self.tests:
            raise ValueError("覆盖率运行计数自相矛盾")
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
        return self


class FormalEvidenceV2(FrozenModel):
    kind: Literal["formal"] = "formal"
    isolation: Literal["none", "docker"]
    environment: ArtifactRef | None = None
    tasks: tuple[FormalTaskEvidenceV2, ...] = Field(min_length=1, max_length=3)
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
    | BackendEvidenceV2,
    Field(discriminator="kind"),
]


class StageResultV2(FrozenModel):
    stage: StageName
    status: StageStatus
    attempt: int = Field(default=0, ge=0, le=5, strict=True)
    rtl_checksum: Sha256 | None = None
    reason_code: Identifier | None = None
    artifacts: tuple[ArtifactRef, ...] = Field(default=(), max_length=64)
    simulation: SimulationEvidenceV2 | None = None
    formal_tasks: tuple[Identifier, ...] = Field(default=(), max_length=3)
    eda: EdaEvidenceV2 | None = None

    @model_validator(mode="after")
    def evidence_required(self) -> Self:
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
        return self


class WorkflowReportV2(FrozenModel):
    schema_version: Literal[2] = 2
    run_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    design: DesignId
    status: RunStatusV2
    simulation_status: Literal["PASSED", "FAILED", "UNKNOWN"] = "UNKNOWN"
    signoff: Literal[False] = False
    options: WorkflowOptionsV2
    request: ArtifactRef
    specification: ArtifactRef | None = None
    rtl: ArtifactRef | None = None
    dependency_manifest: ArtifactRef | None = None
    stages: tuple[StageResultV2, ...] = Field(default=(), max_length=66)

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
        if any(result is not None and result.status == "FAILED"
               and result.rtl_checksum == self.rtl.checksum for result in selected):
            return "FAILED"
        if all(result is not None and result.status == "PASSED"
               and result.rtl_checksum == self.rtl.checksum for result in selected):
            return "PASSED"
        return "UNKNOWN"

    @model_validator(mode="after")
    def delivery_gate(self) -> Self:
        keys = [(stage.stage, stage.attempt) for stage in self.stages]
        if len(keys) != len(set(keys)):
            raise ValueError("阶段与轮次不能重复")
        for ref, kind in (
            (self.request, ArtifactKind.REPORT), (self.specification, ArtifactKind.SPEC),
            (self.rtl, ArtifactKind.RTL), (self.dependency_manifest, ArtifactKind.REPORT),
        ):
            if ref is not None and ref.kind != kind:
                raise ValueError("工作流 Artifact 类型错配")
        for stage in self.stages:
            if stage.simulation is not None and stage.simulation.expected_tests != (
                expected_test_count(self.design, stage.stage)
            ):
                raise ValueError("仿真预期计数与注册表不一致")
            if stage.attempt > self.options.max_debug_attempts:
                raise ValueError("阶段轮次超过请求预算")
            if stage.stage == "coverage" and stage.eda is not None and (
                stage.eda.expected_tests != expected_test_count(self.design, "visible")
            ):
                raise ValueError("覆盖率预期计数与公开测试台不一致")
            if stage.stage == "formal" and stage.eda is not None and (
                {task.task for task in stage.eda.tasks} != set(stage.formal_tasks)
            ):
                raise ValueError("形式证据任务与阶段登记不一致")
        object.__setattr__(self, "simulation_status", self._derive_simulation_status())
        if not set(self.options.formal_tasks) <= set(registered_formal_tasks(self.design)):
            raise ValueError("报告请求了未登记的形式任务")
        if self.status == "PASSED":
            if any(ref is None for ref in (self.specification, self.rtl, self.dependency_manifest)):
                raise ValueError("成功交付缺少规格、RTL 或依赖清单")
            latest = self.final_stages()
            for name in self.options.required_stages():
                result = latest.get(name)
                if result is None or result.status != "PASSED":
                    raise ValueError("请求阶段缺失或未成功，不能交付成功")
                if name != "spec" and result.rtl_checksum != self.rtl.checksum:
                    raise ValueError("不能拼接不同候选 RTL 的成功阶段")
                if name in EDA_STAGES and result.eda is None:
                    raise ValueError("EDA 阶段成功缺少工具证据")
            if self.options.formal_tasks and set(latest["formal"].formal_tasks) != set(
                self.options.formal_tasks
            ):
                raise ValueError("形式报告没有覆盖全部请求任务")
            if self.simulation_status != "PASSED":
                raise ValueError("其他工具结论不能代替公开与隐藏仿真")
        return self
