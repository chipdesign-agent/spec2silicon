"""v2 结构化调试上下文：把真实仿真证据收敛成可审计的小数据。

边界（与 Phase 11 的公开调试视图一致，但不复用其模型）：

* 只接受**可见**仿真的失败现场；隐藏运行的窗口一律不进入上下文，也不回喂模型；
* 信号窗口必须来自测试侧记录器写出的 ``failure_context.json``（FailureWindow v1），
  周期轨迹必须来自 CycleBench 写出的 ``cycle_trace.json``（CycleTrace v2）；
  两者是独立证据、独立 Artifact，一份缺失不得被说成另一份缺失；
* 上述两份都按注册表的 ``public_signals`` 过滤——未登记的内部信号（哪怕是 RTL 里
  真实存在的）不出现；
* 波形只登记"是否采集到 + checksum"，**不解析波形内容**：runner 只产出 vcd，
  且波形时间轴与失败 cycle 的对应关系未经验证，所以上下文里不声称能读出时序；
* 计数、失败用例名与消息全部来自 ``results.xml`` 解析结果，不由模型总结。

本模块只做纯函数式的收集与渲染，不执行工具、不写文件（落盘由节点负责）。
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import Field, ValidationError, model_validator

from app.errors import ChipDesignError, ConfigurationError, StateContractError
from app.models.artifacts import ArtifactRef
from app.models.diagnostics import FailedTest
from app.models.enums import ArtifactKind, FailureKind, Verdict
from app.models.results import SimulationCounts
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cycle_trace import CycleTrace
from app.tools.eda.failure_window import FailureWindow
from app.tools.eda.results_xml import parse_failed_testcases
from app.workflow.v2.contracts import DesignId, FrozenModel, Identifier, Sha256, Visibility
from app.workflow.v2.registry import DesignProfile
from app.workflow.v2.schemas import EvidenceErrorCode, SimulationEvidenceV2

#: 窗口采样上限（与 ``FailureWindow`` 一致，双保险）
WINDOW_SAMPLE_LIMIT = 32
#: 渲染进 prompt 的周期行数上限。上下文有字符预算，行数不设上限会把后面的
#: 波形声明与备注顶掉；只保留靠失败点最近的记录，全量仍在 Artifact 里。
RENDER_CYCLE_ROWS = 16
#: 渲染上限；失败现场只在 prompt 里占一小段
DEFAULT_CONTEXT_CHARS = 6000
_MESSAGE_CHARS = 200


class SignalWindowSample(FrozenModel):
    """过滤后的单周期采样；``signals`` 只含已登记公开信号。"""

    cycle: int = Field(ge=0, strict=True)
    domain: Literal["main", "write", "read"] = "main"
    signals: dict[Identifier, int | None] = Field(default_factory=dict)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if len(self.signals) > WINDOW_SAMPLE_LIMIT:
            raise ValueError("采样信号数超出上限")
        for value in self.signals.values():
            if value is not None and not -(2**64) <= value < 2**64:
                raise ValueError("信号值超出采样上限")
        return self


class CycleWindowSample(FrozenModel):
    """过滤后的单周期记录；inputs 与 observed 保持二分，不得合并。"""

    cycle: int = Field(ge=0, strict=True)
    inputs: dict[Identifier, int] = Field(default_factory=dict)
    observed: dict[Identifier, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        for values in (self.inputs, self.observed):
            if len(values) > WINDOW_SAMPLE_LIMIT:
                raise ValueError("周期信号数超出上限")
            for value in values.values():
                if not -(2**64) <= value < 2**64:
                    raise ValueError("信号值超出采样上限")
        return self


class WaveformEvidence(FrozenModel):
    """波形证据：只有"采集到没有"与引用，没有解析结果。"""

    available: bool = False
    artifact: ArtifactRef | None = None
    format: Literal["vcd"] | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.available != (self.artifact is not None):
            raise ValueError("波形可用性与引用必须一致")
        if self.artifact is not None:
            if self.artifact.kind is not ArtifactKind.WAVEFORM:
                raise ValueError("波形引用必须指向 WAVEFORM Artifact")
            if self.format != "vcd":
                raise ValueError("runner 目前只产出 vcd，不能标注其他格式")
        elif self.format is not None:
            raise ValueError("没有波形引用时不能声明格式")
        return self


#: 一次运行最多登记的 suite 数（主 suite + additional_suites 上限 8）。
MAX_SUITES = 9

#: 单份证据在调试上下文里的状态。``rejected`` 是本轮新增：文件可解析但**契约不合法**
#: （类别 / 可见性 / 类型不符），拒绝作为调试输入——此前这种情况会中止整个上下文构建。
EvidenceState = Literal["absent", "invalid", "archived", "provided", "rejected"]

#: suite 未进入详细证据的原因；按固定优先级判定，重复输入必得相同结果。
ExclusionReason = Literal["passed", "timed_out", "missing_testcases", "skipped", "exit_code"]


class ExcludedSuite(FrozenModel):
    """未进入详细证据的 suite：只保留可观测摘要，**不作修复锚点、不进详细证据**。

    覆盖三类：通过的、超时的、以及**未通过但没有失败用例**的（用例缺失 / 被跳过 /
    退出码非 0）。后者在旧实现里完全不可见，本轮补上。
    """

    suite: Identifier | None = None
    position: int = Field(default=0, ge=0, strict=True)
    tests: int = Field(default=0, ge=0, strict=True)
    expected_tests: int = Field(default=0, ge=0, strict=True)
    failures: int = Field(default=0, ge=0, strict=True)
    skipped: int = Field(default=0, ge=0, strict=True)
    timed_out: bool = Field(default=False, strict=True)
    exit_code: int | None = Field(default=None, strict=True)
    reason: ExclusionReason


class SuiteEvidence(FrozenModel):
    """单个失败 suite 的独立证据；不同 suite 之间不得合并、不得互相顶替。

    两套 cycle 计数器在这里同样是**两个字段**：``failure_cycle`` 只属于 FailureWindow，
    ``cycle_failure_cycle`` 只属于 CycleTrace，不得互相推导、不得合并。
    """

    suite: Identifier | None = None
    #: 该 suite 在原始顺序中的位置（主 suite 在前，附加 suite 按注册顺序）。
    position: int = Field(default=0, ge=0, strict=True)
    tests: int = Field(default=0, ge=0, strict=True)
    failures: int = Field(default=0, ge=0, strict=True)
    skipped: int = Field(default=0, ge=0, strict=True)
    timed_out: bool = Field(default=False, strict=True)
    #: 旧版单 suite 上下文没有这个字段，渲染时按“未知”处理，不猜。
    exit_code: int | None = Field(default=None, strict=True)
    #: 登记的期望用例数；旧版上下文没有，渲染时按“未知”处理，不猜。
    expected_tests: int | None = Field(default=None, ge=0, strict=True)
    results_xml: ArtifactRef
    execution: ArtifactRef
    failed_tests: tuple[FailedTest, ...] = Field(default=(), max_length=64)
    #: Artifact 中的失败用例总数；渲染据此声明截断（旧上下文未知时为 0）。
    failed_tests_total: int = Field(default=0, ge=0, strict=True)
    failure_window: ArtifactRef | None = None
    failure_window_error: EvidenceErrorCode | None = None
    window_state: EvidenceState | None = None
    signal_window: tuple[SignalWindowSample, ...] = Field(
        default=(), max_length=WINDOW_SAMPLE_LIMIT
    )
    failure_cycle: int | None = Field(default=None, ge=0)
    cycle_trace: ArtifactRef | None = None
    cycle_trace_error: EvidenceErrorCode | None = None
    trace_state: EvidenceState | None = None
    cycle_window: tuple[CycleWindowSample, ...] = Field(
        default=(), max_length=WINDOW_SAMPLE_LIMIT
    )
    cycle_failure_cycle: int | None = Field(default=None, ge=0)
    #: Artifact 中的原始数量；渲染据此同时声明“原始 / 提供 / 省略”。
    window_samples_total: int = Field(default=0, ge=0, strict=True)
    cycle_records_total: int = Field(default=0, ge=0, strict=True)
    #: 构造期是否发生裁剪（原始数量多于进入上下文的数量）。
    truncated: bool = False
    notes: tuple[str, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def isolated(self) -> Self:
        if self.results_xml.kind is not ArtifactKind.RESULTS_XML:
            raise ValueError("suite 计数必须引用 results.xml Artifact")
        if self.execution.kind is not ArtifactKind.REPORT:
            raise ValueError("suite 执行报告必须是 REPORT Artifact")
        if self.results_xml.run_id != self.execution.run_id:
            raise ValueError("suite 的 XML 与执行报告必须属于同一工具调用")
        if self.failure_window is not None and self.failure_window.kind is not ArtifactKind.REPORT:
            raise ValueError("失败窗口必须是 REPORT Artifact")
        if self.cycle_trace is not None and self.cycle_trace.kind is not ArtifactKind.REPORT:
            raise ValueError("周期轨迹必须是 REPORT Artifact")
        # 两套证据各自校验：只引用不解读、只解读不引用，都算契约不一致。
        if self.signal_window:
            if self.failure_window is None or self.failure_cycle is None:
                raise ValueError("有采样时必须保留原始窗口引用与失败 cycle")
            cycles = [sample.cycle for sample in self.signal_window]
            if cycles != sorted(set(cycles)) or cycles[-1] != self.failure_cycle:
                raise ValueError("失败窗口必须有序且以失败采样结尾")
        elif self.failure_cycle is not None:
            raise ValueError("没有采样时不能声明失败 cycle")
        if self.cycle_window:
            if self.cycle_trace is None or self.cycle_failure_cycle is None:
                raise ValueError("有周期轨迹时必须保留轨迹引用与周期失败 cycle")
            trace_cycles = [record.cycle for record in self.cycle_window]
            if trace_cycles != sorted(trace_cycles) or trace_cycles[-1] != self.cycle_failure_cycle:
                raise ValueError("周期轨迹必须非递减且以失败周期结尾")
        elif self.cycle_failure_cycle is not None:
            raise ValueError("没有周期记录时不能声明周期失败 cycle")
        if self.window_samples_total < len(self.signal_window):
            raise ValueError("原始采样数不能少于进入上下文的采样数")
        if self.cycle_records_total < len(self.cycle_window):
            raise ValueError("原始记录数不能少于进入上下文的记录数")
        if self.failed_tests_total < len(self.failed_tests):
            raise ValueError("失败用例总数不能少于进入上下文的条数")
        # 身份约定：稳定身份是 ``suite``（模块名）；``position`` 只是本上下文内的原始顺序。
        # 身份缺失只允许出现在单 suite（legacy）上下文，此时 position 必须是 0。
        if self.suite is None and self.position != 0:
            raise ValueError("身份缺失只允许出现在单 suite 上下文（position 必须为 0）")
        # 类型化四态：None 表示旧 Artifact 未登记，交给渲染层按引用与记录推导。
        for state, ref, error, rows in (
            (self.window_state, self.failure_window, self.failure_window_error, self.signal_window),
            (self.trace_state, self.cycle_trace, self.cycle_trace_error, self.cycle_window),
        ):
            if state is None:
                continue
            if state == "provided" and (ref is None or not rows):
                raise ValueError("已提供状态必须同时有引用与记录")
            if state == "archived" and (ref is None or rows):
                raise ValueError("已归档状态必须有引用且没有进入上下文的记录")
            if state == "invalid" and (ref is not None or error is None or rows):
                raise ValueError("判读失败状态必须没有引用、必须有失败码且没有记录")
            if state == "absent" and (ref is not None or error is not None or rows):
                raise ValueError("未生成状态必须没有引用、没有失败码、没有记录")
            if state == "rejected" and rows:
                raise ValueError("被拒绝的证据不得进入上下文")
        return self


class DebugContextV2(FrozenModel):
    """一次可见仿真失败的 v2 调试上下文（结构化小数据）。"""

    schema_version: Literal[2] = 2
    design: DesignId
    visibility: Visibility
    attempt: int = Field(ge=0, le=5, strict=True)
    rtl_checksum: Sha256
    bundle_digest: Sha256 | None = None
    verification_digest: Sha256 | None = None
    suite: str | None = None
    verdict: Verdict
    failure_kind: FailureKind
    counts: SimulationCounts
    failed_tests: tuple[FailedTest, ...] = Field(default=(), max_length=64)
    results_xml: ArtifactRef
    execution: ArtifactRef
    log: ArtifactRef | None = None
    failure_window: ArtifactRef | None = None
    signal_window: tuple[SignalWindowSample, ...] = Field(
        default=(), max_length=WINDOW_SAMPLE_LIMIT
    )
    #: 周期轨迹的原始引用与过滤后记录；与 failure_window / signal_window 互不代替。
    cycle_trace: ArtifactRef | None = None
    cycle_window: tuple[CycleWindowSample, ...] = Field(
        default=(), max_length=WINDOW_SAMPLE_LIMIT
    )
    failure_cycle: int | None = Field(default=None, ge=0)
    #: CycleBench 自己的失败周期序号。**不复用** ``failure_cycle``：两套记录器各自计数，
    #: 合并成一个字段等于把 FailureWindow 的锚点换成另一个坐标系，且无法互相校验。
    cycle_failure_cycle: int | None = Field(default=None, ge=0)
    waveform: WaveformEvidence = Field(default_factory=WaveformEvidence)
    attribution: str = ""
    notes: tuple[str, ...] = Field(default=(), max_length=8)
    #: 全部失败 suite 的独立证据；空表示旧版单 suite 上下文（向后兼容）。
    suites: tuple[SuiteEvidence, ...] = Field(default=(), max_length=MAX_SUITES)
    #: 未进入详细证据的 suite（通过 / 超时 / 用例缺失等）；只保留可观测摘要。
    excluded: tuple[ExcludedSuite, ...] = Field(default=(), max_length=MAX_SUITES)
    #: 全部 suite（含通过）的总体计数；预算不足时仍能给出全局规模。
    overall_counts: SimulationCounts | None = None

    @model_validator(mode="after")
    def window_consistent(self) -> Self:
        if self.visibility != "visible":
            raise ValueError("调试上下文只由可见运行构建")
        if self.results_xml.kind is not ArtifactKind.RESULTS_XML:
            raise ValueError("失败计数必须引用 results.xml Artifact")
        if self.execution.kind is not ArtifactKind.REPORT:
            raise ValueError("执行报告必须是 REPORT Artifact")
        if self.failure_window is not None and self.failure_window.kind is not ArtifactKind.REPORT:
            raise ValueError("失败窗口必须是 REPORT Artifact")
        if self.cycle_trace is not None and self.cycle_trace.kind is not ArtifactKind.REPORT:
            raise ValueError("周期轨迹必须是 REPORT Artifact")
        if self.signal_window:
            if self.failure_window is None or self.failure_cycle is None:
                raise ValueError("有采样时必须保留原始窗口引用与失败 cycle")
            cycles = [sample.cycle for sample in self.signal_window]
            if cycles != sorted(set(cycles)) or cycles[-1] != self.failure_cycle:
                raise ValueError("失败窗口必须有序且以失败采样结尾")
        elif self.failure_cycle is not None:
            raise ValueError("没有采样时不能声明失败 cycle")
        # 周期轨迹独立校验：只引用不解读、只解读不引用，都算契约不一致。
        if self.cycle_window:
            if self.cycle_trace is None or self.cycle_failure_cycle is None:
                raise ValueError("有周期轨迹时必须保留轨迹引用与周期失败 cycle")
            trace_cycles = [record.cycle for record in self.cycle_window]
            if trace_cycles != sorted(trace_cycles) or trace_cycles[-1] != self.cycle_failure_cycle:
                raise ValueError("周期轨迹必须非递减且以失败周期结尾")
        elif self.cycle_failure_cycle is not None:
            raise ValueError("没有周期记录时不能声明周期失败 cycle")
        if self.suites:
            identities = [suite.suite for suite in self.suites]
            if len(set(identities)) != len(identities):
                raise ValueError("失败 suite 身份重复")
            positions = [suite.position for suite in self.suites]
            if positions != sorted(set(positions)):
                raise ValueError("失败 suite 的原始顺序必须严格递增且不重复")
        if self.excluded:
            excluded_positions = [item.position for item in self.excluded]
            if excluded_positions != sorted(set(excluded_positions)):
                raise ValueError("被排除 suite 的原始顺序必须严格递增且不重复")
        if self.suites and self.excluded and {suite.position for suite in self.suites} & {
            item.position for item in self.excluded
        }:
            raise ValueError("同一 suite 不能既进入详细证据又被排除")
        return self


def _absent_note(label: str, filename: str, error: str | None) -> str:
    """区分“没文件”与“有文件但读不懂”。

    后者不能写成前者：那会把一份已经产出的失败现场说成不存在，正是旧版把
    CycleBench 轨迹当成“测试侧未写出信号采样”的假陈述源头。
    """
    if error is not None:
        return f"{label}：文件已写出但判读失败（{error}）；原始证据已归档，未进入调试输入"
    return f"{label}：本次运行未写出 {filename}"


def _load_window(
    profile: DesignProfile,
    store: ArtifactStore,
    evidence: SimulationEvidenceV2,
    visibility: Visibility,
) -> tuple[tuple[SignalWindowSample, ...], int | None, ArtifactRef | None, str, int]:
    """读取并过滤测试侧窗口；任何不一致都 fail-closed。

    末位返回值是 Artifact 中的**原始采样数**，用于渲染时同时声明“原始 / 提供 / 省略”。
    """
    ref = evidence.failure_window
    if ref is None:
        return (), None, None, _absent_note(
            "FailureWindow 现场不可用", "failure_context.json", evidence.failure_window_error
        ), 0
    if ref.kind is not ArtifactKind.REPORT:
        raise StateContractError("失败窗口必须是 REPORT Artifact", uri=ref.uri)
    try:
        # read_bytes 会校验 checksum；窗口内容再按 FailureWindow 严格解析
        window = FailureWindow.model_validate_json(store.read_bytes(ref))
    except ValidationError as exc:
        raise StateContractError("失败窗口内容非法，拒绝作为调试输入", uri=ref.uri) from exc
    if window.visibility != visibility:
        raise StateContractError(
            "失败窗口可见性与本次仿真不一致",
            uri=ref.uri,
            window=window.visibility,
            run=visibility,
        )
    if window.failure_kind != "SIMULATION_MISMATCH":
        raise StateContractError(
            "失败窗口类别为断言失败；v2 只对仿真结果不一致做自动修复",
            uri=ref.uri,
            kind=window.failure_kind,
        )
    allowed = set(profile.public_signals)
    samples = tuple(
        SignalWindowSample(
            cycle=sample.cycle,
            domain=sample.domain,
            signals={
                name: value for name, value in sample.signals.items() if name in allowed
            },
        )
        for sample in window.samples[-WINDOW_SAMPLE_LIMIT:]
    )
    if not any(sample.signals for sample in samples):
        return (), None, ref, "失败窗口没有任何已登记公开信号：采样已丢弃", len(window.samples)
    note = (
        f"失败窗口来自测试侧记录器：{len(samples)} 个采样，"
        f"失败 cycle={window.failure_cycle}"
    )
    return samples, window.failure_cycle, ref, note, len(window.samples)


def _load_cycle_trace(
    profile: DesignProfile,
    store: ArtifactStore,
    evidence: SimulationEvidenceV2,
    visibility: Visibility,
) -> tuple[tuple[CycleWindowSample, ...], int | None, ArtifactRef | None, str, int]:
    """读取并过滤 CycleBench 周期轨迹；契约不一致直接 fail-closed。

    末位返回值是 Artifact 中的**原始记录数**，用于渲染时同时声明“原始 / 提供 / 省略”。
    """
    ref = evidence.cycle_trace
    if ref is None:
        return (), None, None, _absent_note(
            "周期轨迹不可用", "cycle_trace.json", evidence.cycle_trace_error
        ), 0
    if ref.kind is not ArtifactKind.REPORT:
        raise StateContractError("周期轨迹必须是 REPORT Artifact", uri=ref.uri)
    try:
        # read_bytes 会校验 checksum；内容再按 CycleTrace 严格解析（schema 2 + source）。
        trace = CycleTrace.model_validate_json(store.read_bytes(ref))
    except ValidationError as exc:
        raise StateContractError("周期轨迹内容非法，拒绝作为调试输入", uri=ref.uri) from exc
    if trace.visibility != visibility:
        raise StateContractError(
            "周期轨迹可见性与本次仿真不一致",
            uri=ref.uri,
            trace=trace.visibility,
            run=visibility,
        )
    allowed = set(profile.public_signals)
    records = tuple(
        CycleWindowSample(
            cycle=record.cycle,
            inputs={name: value for name, value in record.inputs.items() if name in allowed},
            observed={name: value for name, value in record.observed.items() if name in allowed},
        )
        for record in trace.cycles[-WINDOW_SAMPLE_LIMIT:]
    )
    if not any(record.inputs or record.observed for record in records):
        return (), None, ref, "周期轨迹没有任何已登记公开信号：记录已丢弃", len(trace.cycles)
    note = (
        f"周期轨迹来自 CycleBench：{len(records)} 条记录，"
        f"失败 cycle={trace.failure_cycle}"
    )
    return records, trace.failure_cycle, ref, note, len(trace.cycles)


def failing_suites(evidence: SimulationEvidenceV2) -> tuple[SimulationEvidenceV2, ...]:
    """按原始顺序收集所有失败且未超时的 suite；主 suite 与附加 suite 一视同仁。

    规则是确定性的：只看 ``failures > 0`` 与 ``not timed_out``。某个 suite 缺证据
    不会让它被跳过（缺失由它自己的状态行说明），排在后面也不会被丢掉。
    """
    return tuple(
        entry
        for entry in (evidence, *evidence.additional_suites)
        if entry.failures > 0 and not entry.timed_out
    )


def _exclusion_reason(entry: SimulationEvidenceV2) -> ExclusionReason:
    """按固定优先级给出排除原因；重复输入必得相同结果。"""
    if entry.timed_out:
        return "timed_out"
    if entry.tests != entry.expected_tests:
        return "missing_testcases"
    if entry.skipped > 0:
        return "skipped"
    if entry.exit_code != 0:
        return "exit_code"
    return "passed"


def _suite_failed_tests(
    store: ArtifactStore, evidence: SimulationEvidenceV2, *, provided: Sequence[FailedTest]
) -> tuple[tuple[FailedTest, ...], int, str | None]:
    """优先用调用方已解析的结果；否则自行读取，读不懂只记备注、不阻断本轮。

    返回 ``(进入上下文的失败用例, Artifact 中的总数, 备注)``；总数用于渲染时显式声明截断。
    """
    if provided:
        return tuple(provided)[:64], len(provided), None
    try:
        failed = parse_failed_testcases(store.path_of(evidence.results_xml))
    except (ChipDesignError, OSError, ValueError) as exc:
        code = getattr(exc, "code", "RESULTS_XML_INVALID")
        return (), 0, f"失败用例明细不可读（{code}）；计数仍来自 evidence"
    return tuple(failed)[:64], len(failed), None


def _evidence_state(
    ref: ArtifactRef | None, error: str | None, rows: Sequence[object]
) -> EvidenceState:
    """由引用 / 判读失败码 / 进入上下文的记录推导状态（rejected 由构造方显式给出）。"""
    if ref is None:
        return "invalid" if error is not None else "absent"
    return "provided" if rows else "archived"


@dataclass(frozen=True)
class _Rejected:
    """非锚点 suite 的证据契约不合法：降级为 rejected，不牵连其他 suite。"""

    label: str
    ref: ArtifactRef | None
    reason: str


def _guarded(loader, *, strict: bool, label: str, ref: ArtifactRef | None):
    """锚点 suite 保持 fail-closed；非锚点 suite 降级为 rejected。"""
    try:
        return loader()
    except StateContractError as exc:
        if strict:
            raise
        return _Rejected(label=label, ref=ref, reason=exc.message)


def _suite_evidence(
    profile: DesignProfile,
    store: ArtifactStore,
    evidence: SimulationEvidenceV2,
    *,
    visibility: Visibility,
    position: int,
    provided_failed_tests: Sequence[FailedTest],
    strict: bool,
) -> SuiteEvidence:
    """读取单个失败 suite 的两份独立证据；不与其他 suite 共享任何字段。

    ``strict=True``（锚点 suite）保持既有 fail-closed；非锚点 suite 的契约违规降级为
    ``rejected`` 状态 + 备注，不牵连其他 suite（聚合后不能因为一个 suite 的坏证据
    就把整轮 Debug 阻断）。
    """
    window = _guarded(
        lambda: _load_window(profile, store, evidence, visibility),
        strict=strict, label="失败窗口", ref=evidence.failure_window,
    )
    trace = _guarded(
        lambda: _load_cycle_trace(profile, store, evidence, visibility),
        strict=strict, label="周期轨迹", ref=evidence.cycle_trace,
    )
    notes: list[str] = []
    if isinstance(window, _Rejected):
        samples: tuple[SignalWindowSample, ...] = ()
        window_cycle: int | None = None
        window_total = 0
        window_ref = (
            window.ref if window.ref is not None and window.ref.kind is ArtifactKind.REPORT else None
        )
        window_state: EvidenceState = "rejected"
        notes.append(f"{window.label}契约不合法，拒绝作为调试输入（{window.reason}）")
    else:
        samples, window_cycle, window_ref, window_note, window_total = window
        window_state = _evidence_state(window_ref, evidence.failure_window_error, samples)
        if window_note:
            notes.append(window_note)
    if isinstance(trace, _Rejected):
        records: tuple[CycleWindowSample, ...] = ()
        trace_cycle: int | None = None
        trace_total = 0
        trace_ref = (
            trace.ref if trace.ref is not None and trace.ref.kind is ArtifactKind.REPORT else None
        )
        trace_state: EvidenceState = "rejected"
        notes.append(f"{trace.label}契约不合法，拒绝作为调试输入（{trace.reason}）")
    else:
        records, trace_cycle, trace_ref, trace_note, trace_total = trace
        trace_state = _evidence_state(trace_ref, evidence.cycle_trace_error, records)
        if trace_note:
            notes.append(trace_note)
    failed, failed_total, failed_note = _suite_failed_tests(
        store, evidence, provided=provided_failed_tests
    )
    if failed_note:
        notes.append(failed_note)
    return SuiteEvidence(
        suite=evidence.suite,
        position=position,
        tests=evidence.tests,
        failures=evidence.failures,
        skipped=evidence.skipped,
        timed_out=evidence.timed_out,
        exit_code=evidence.exit_code,
        expected_tests=evidence.expected_tests,
        results_xml=evidence.results_xml,
        execution=evidence.execution,
        failed_tests=failed,
        failed_tests_total=failed_total,
        failure_window=window_ref,
        failure_window_error=evidence.failure_window_error,
        window_state=window_state,
        signal_window=samples,
        failure_cycle=window_cycle,
        cycle_trace=trace_ref,
        cycle_trace_error=evidence.cycle_trace_error,
        trace_state=trace_state,
        cycle_window=records,
        cycle_failure_cycle=trace_cycle,
        window_samples_total=window_total,
        cycle_records_total=trace_total,
        truncated=window_total > len(samples) or trace_total > len(records),
        notes=tuple(notes)[:8],
    )


def build_debug_context(
    *,
    profile: DesignProfile,
    store: ArtifactStore,
    evidence: SimulationEvidenceV2,
    visibility: Visibility,
    attempt: int,
    rtl_checksum: Sha256,
    failed_tests: Sequence[FailedTest],
    log: ArtifactRef | None = None,
    attribution: str = "",
) -> DebugContextV2:
    """收集一次可见失败的上下文；隐藏运行直接拒绝。

    多 suite：全部失败 suite 各自独立成段（``suites``），顶层字段继续镜像**首个**
    失败 suite（即锚点），保持与 Stage B 单 suite 行为兼容；两套 cycle 计数器在每一段里
    都各自保留，不合并、不互相推导。

    锚点保护：只有锚点 suite 的证据契约违规才 fail-closed；其他失败 suite 降级为
    ``rejected``，不牵连整轮 Debug。未进入详细证据的 suite（通过 / 超时 / 用例缺失等）
    一律进 ``excluded``，保留可观测摘要但不作锚点。
    """
    if visibility != "visible":
        raise ConfigurationError(
            "隐藏运行不构建调试上下文（失败现场不回喂模型）", visibility=visibility
        )
    entries = (evidence, *evidence.additional_suites)
    suites: list[SuiteEvidence] = []
    excluded: list[ExcludedSuite] = []
    for position, entry in enumerate(entries):
        if entry.failures > 0 and not entry.timed_out:
            suites.append(
                _suite_evidence(
                    profile, store, entry,
                    visibility=visibility, position=position,
                    provided_failed_tests=failed_tests if not suites else (),
                    strict=not suites,
                )
            )
            continue
        excluded.append(
            ExcludedSuite(
                suite=entry.suite, position=position,
                tests=entry.tests, expected_tests=entry.expected_tests,
                failures=entry.failures, skipped=entry.skipped,
                timed_out=entry.timed_out, exit_code=entry.exit_code,
                reason=_exclusion_reason(entry),
            )
        )
    if not suites:
        raise StateContractError("没有失败的 suite 证据，不能构建调试上下文")
    primary = suites[0]
    overall = SimulationCounts(
        tests=sum(entry.tests for entry in entries),
        failures=sum(entry.failures for entry in entries),
        skipped=sum(entry.skipped for entry in entries),
    )
    waveform = WaveformEvidence(
        available=evidence.waveform is not None,
        artifact=evidence.waveform,
        format="vcd" if evidence.waveform is not None else None,
    )
    notes = tuple(item for item in (attribution.strip(), *primary.notes) if item)
    return DebugContextV2(
        design=profile.design,
        visibility=visibility,
        attempt=attempt,
        rtl_checksum=rtl_checksum,
        bundle_digest=evidence.bundle_digest,
        verification_digest=evidence.verification_digest,
        suite=primary.suite,
        verdict=Verdict.FAIL,
        failure_kind=FailureKind.SIMULATION_MISMATCH,
        counts=SimulationCounts(
            tests=primary.tests, failures=primary.failures, skipped=primary.skipped
        ),
        failed_tests=primary.failed_tests,
        results_xml=primary.results_xml,
        execution=primary.execution,
        log=log,
        failure_window=primary.failure_window,
        signal_window=primary.signal_window,
        cycle_trace=primary.cycle_trace,
        cycle_window=primary.cycle_window,
        failure_cycle=primary.failure_cycle,
        cycle_failure_cycle=primary.cycle_failure_cycle,
        waveform=waveform,
        attribution=attribution.strip(),
        notes=notes,
        suites=tuple(suites),
        excluded=tuple(excluded),
        overall_counts=overall,
    )


def _signal_columns(samples: tuple[SignalWindowSample, ...]) -> list[str]:
    names: set[str] = set()
    for sample in samples:
        names.update(sample.signals)
    return sorted(names)


def _cycle_columns(records: tuple[CycleWindowSample, ...], field: str) -> list[str]:
    names: set[str] = set()
    for record in records:
        names.update(getattr(record, field))
    return sorted(names)


def _block_len(lines: Sequence[str]) -> int:
    """按“每行 + 一个换行”估算块长度；预算分配只用它，结果是确定性的。"""
    return sum(len(line) + 1 for line in lines)


@dataclass(frozen=True)
class SuiteAllocation:
    """单个 suite 在本次渲染中实际拿到的详细证据行数（确定性预算的结果）。"""

    suite: Identifier | None
    position: int
    budget: int
    window_rows: int
    cycle_rows: int
    window_total: int
    cycle_total: int
    window_ref: ArtifactRef | None
    cycle_ref: ArtifactRef | None
    truncated: bool


def _suite_views(context: DebugContextV2) -> tuple[SuiteEvidence, ...]:
    """旧版单 suite 上下文（无 ``suites``）按一个 suite 渲染，保证旧 Artifact 照常可用。"""
    if context.suites:
        return context.suites
    return (
        SuiteEvidence(
            suite=context.suite,
            position=0,
            tests=context.counts.tests,
            failures=context.counts.failures,
            skipped=context.counts.skipped,
            results_xml=context.results_xml,
            execution=context.execution,
            failed_tests=context.failed_tests,
            failed_tests_total=len(context.failed_tests),
            failure_window=context.failure_window,
            window_state=_evidence_state(
                context.failure_window, None, context.signal_window
            ),
            signal_window=context.signal_window,
            failure_cycle=context.failure_cycle,
            cycle_trace=context.cycle_trace,
            trace_state=_evidence_state(context.cycle_trace, None, context.cycle_window),
            cycle_window=context.cycle_window,
            cycle_failure_cycle=context.cycle_failure_cycle,
            window_samples_total=len(context.signal_window),
            cycle_records_total=len(context.cycle_window),
            notes=tuple(note for note in context.notes if note != context.attribution),
        ),
    )


def _header_lines(context: DebugContextV2) -> list[str]:
    lines = [
        f"第 {context.attempt + 1} 轮仿真失败：verdict={context.verdict.value}，"
        f"kind={context.failure_kind.value}，visibility={context.visibility}",
        f"计数（首个失败 suite）：tests={context.counts.tests} failures={context.counts.failures} "
        f"skipped={context.counts.skipped}",
        f"被测 RTL checksum：{context.rtl_checksum}",
        f"完整工程身份：{context.bundle_digest or 'legacy/unknown'}；suite={context.suite or 'legacy/unknown'}",
        f"验证依赖身份：{context.verification_digest or 'legacy/unknown'}",
    ]
    if context.overall_counts is not None:
        lines.append(
            f"全部 suite 合计：tests={context.overall_counts.tests} "
            f"failures={context.overall_counts.failures} skipped={context.overall_counts.skipped}"
            "（含通过的 suite）"
        )
    return lines


def _window_state_line(suite: SuiteEvidence) -> str:
    state = suite.window_state or _evidence_state(
        suite.failure_window, suite.failure_window_error, suite.signal_window
    )
    if state == "provided":
        total = suite.window_samples_total or len(suite.signal_window)
        return (
            f"失败窗口（FailureWindow 契约）：可用（{len(suite.signal_window)}/{total} 个采样）；"
            f"失败采样位于 cycle={suite.failure_cycle}"
        )
    if state == "archived":
        return "失败窗口（FailureWindow 契约）：已归档但无已登记公开信号，未进入上下文。"
    if state == "rejected":
        return "失败窗口（FailureWindow 契约）：已归档但契约不合法，拒绝作为调试输入（详见备注）。"
    if state == "invalid":
        return "失败窗口（FailureWindow 契约）：文件已写出但判读失败；原始证据已归档，未进入调试输入。"
    return "失败窗口（FailureWindow 契约）：不可用；不代表周期轨迹也不存在。"


def _trace_state_line(suite: SuiteEvidence) -> str:
    state = suite.trace_state or _evidence_state(
        suite.cycle_trace, suite.cycle_trace_error, suite.cycle_window
    )
    if state == "provided":
        total = suite.cycle_records_total or len(suite.cycle_window)
        return (
            f"周期轨迹（CycleTrace 契约）：可用（{len(suite.cycle_window)}/{total} 条记录）；"
            f"失败周期位于 cycle={suite.cycle_failure_cycle}（测试侧序号，未映射到波形时间）。"
        )
    if state == "archived":
        return "周期轨迹（CycleTrace 契约）：已归档但无已登记公开信号，未进入上下文。"
    if state == "rejected":
        return "周期轨迹（CycleTrace 契约）：已归档但契约不合法，拒绝作为调试输入（详见备注）。"
    if state == "invalid":
        return "周期轨迹（CycleTrace 契约）：文件已写出但判读失败；原始证据已归档，未进入调试输入。"
    return "周期轨迹（CycleTrace 契约）：不可用；不代表失败窗口也不存在。"


def _suite_summary_lines(suite: SuiteEvidence) -> list[str]:
    """第一层：身份 + 失败摘要 + 两份证据的独立状态；任何预算下都必须保留。"""
    identity = suite.suite or f"suite#{suite.position}"
    exit_code = "未知" if suite.exit_code is None else suite.exit_code
    if suite.expected_tests is None:
        expected = "登记数未知"
        marker = ""
    else:
        expected = f"登记 {suite.expected_tests}"
        marker = "，用例缺失" if suite.tests != suite.expected_tests else ""
    lines = [
        f"失败 suite {identity}（原始顺序 #{suite.position}）：tests={suite.tests}（{expected}{marker}） "
        f"failures={suite.failures} skipped={suite.skipped} timed_out={suite.timed_out} "
        f"exit_code={exit_code}",
    ]
    if suite.failed_tests:
        lines.append("失败用例（名字与消息均来自真实 results.xml）：")
        for test in suite.failed_tests:
            message = " ".join(test.message_head.split())[:_MESSAGE_CHARS]
            lines.append(f"- {test.name}（{test.kind}）：{message or '（无消息）'}")
        if suite.failed_tests_total > len(suite.failed_tests):
            lines.append(
                f"（失败用例截断：原始 {suite.failed_tests_total} 条，"
                f"提供 {len(suite.failed_tests)} 条，"
                f"省略 {suite.failed_tests_total - len(suite.failed_tests)} 条；"
                f"全量见 {suite.results_xml.uri}）"
            )
    else:
        lines.append("失败用例：（results.xml 未给出用例名，请按计数与规格逐条核对）")
    lines.append(_window_state_line(suite))
    lines.append(_trace_state_line(suite))
    lines.extend(f"备注：{note}" for note in suite.notes if note)
    return lines


#: 被排除 suite 的可读原因；与 ``ExclusionReason`` 一一对应。
_REASON_TEXT = {
    "passed": "通过",
    "timed_out": "超时（证据不可信，不进详细证据）",
    "missing_testcases": "用例缺失（tests≠expected_tests）",
    "skipped": "存在被跳过的用例",
    "exit_code": "退出码非 0",
}


def _excluded_lines(context: DebugContextV2) -> list[str]:
    """被排除 suite 的可观测摘要：进第一层，但**不作为修复锚点、不进详细证据**。"""
    if not context.excluded:
        return []
    lines = [f"未进入详细证据的 suite：{len(context.excluded)} 个（不作为修复锚点）"]
    for item in context.excluded:
        identity = item.suite or f"suite#{item.position}"
        exit_code = "未知" if item.exit_code is None else item.exit_code
        lines.append(
            f"- {identity}（原始顺序 #{item.position}）：tests={item.tests} "
            f"expected_tests={item.expected_tests} failures={item.failures} "
            f"skipped={item.skipped} timed_out={item.timed_out} exit_code={exit_code}；"
            f"排除原因={_REASON_TEXT[item.reason]}"
        )
    return lines


def _suite_minimal_line(suite: SuiteEvidence) -> str:
    """预算被第一层撞爆时的降级行：仍然每个失败 suite 一行，绝不静默删除。"""
    identity = suite.suite or f"suite#{suite.position}"
    return (
        f"失败 suite {identity}（原始顺序 #{suite.position}）：tests={suite.tests} "
        f"failures={suite.failures} skipped={suite.skipped} timed_out={suite.timed_out}；"
        f"{_window_state_line(suite)} {_trace_state_line(suite)}"
    )


def _window_detail(suite: SuiteEvidence) -> tuple[list[str], list[str]]:
    """返回 (表头行, 数据行)；没有采样时不产出任何表格。"""
    if not suite.signal_window:
        return [], []
    columns = _signal_columns(suite.signal_window)
    header = [
        "失败窗口（FailureRecorder 采样，只含已登记公开信号；十进制、'—' 表示未采到）：",
        "cycle | " + " | ".join(columns),
    ]
    rows = []
    for sample in suite.signal_window:
        cells = [
            "—" if sample.signals.get(name) is None else str(sample.signals[name])
            for name in columns
        ]
        rows.append(f"{sample.cycle} | " + " | ".join(cells))
    return header, rows


def _cycle_detail(suite: SuiteEvidence) -> tuple[list[str], list[str]]:
    if not suite.cycle_window:
        return [], []
    records = suite.cycle_window[-RENDER_CYCLE_ROWS:]
    input_columns = _cycle_columns(suite.cycle_window, "inputs")
    observed_columns = _cycle_columns(suite.cycle_window, "observed")
    header = [
        "周期轨迹（CycleBench，只含已登记公开信号；cycle 是测试侧自增序号，"
        "与波形时间轴无对应关系）：",
        f"cycle | in[{', '.join(input_columns) or '—'}] | "
        f"obs[{', '.join(observed_columns) or '—'}]",
    ]
    rows = []
    for record in records:
        cells_in = ", ".join(
            f"{name}={record.inputs[name]}" for name in input_columns if name in record.inputs
        )
        cells_obs = ", ".join(
            f"{name}={record.observed[name]}"
            for name in observed_columns
            if name in record.observed
        )
        rows.append(f"{record.cycle} | in[{cells_in or '—'}] | obs[{cells_obs or '—'}]")
    return header, rows


#: 截断声明行的预留长度；保证“省略了多少”这句话本身不会被预算吃掉。
_TRUNCATION_RESERVE = 200


def _truncation_line(kind: str, total: int, provided: int, ref: ArtifactRef | None) -> str:
    omitted = max(0, total - provided)
    where = ref.uri if ref is not None else "未归档"
    return (
        f"（{kind}截断：原始 {total} 条，提供 {provided} 条，省略 {omitted} 条；全量见 {where}）"
    )


def _fit_block(
    header: list[str],
    rows: list[str],
    *,
    budget: int,
    kind: str,
    total: int,
    ref: ArtifactRef | None,
) -> tuple[list[str], int]:
    """在预算内放入表头与尽量多的数据行；被省略时显式声明 原始/提供/省略/Artifact。"""
    if not header:
        return [], 0
    if _block_len(header) > budget:
        return [_truncation_line(kind, total, 0, ref)], 0
    available = budget - _block_len(header) - _TRUNCATION_RESERVE
    kept = 0
    used = 0
    for row in rows:
        cost = len(row) + 1
        if used + cost > available:
            break
        used += cost
        kept += 1
    out = [*header, *rows[:kept]]
    if kept < total:
        out.append(_truncation_line(kind, total, kept, ref))
    return out, kept


def _render_suite_detail(
    suite: SuiteEvidence, *, budget: int
) -> tuple[list[str], SuiteAllocation]:
    window_header, window_rows = _window_detail(suite)
    window_total = suite.window_samples_total or len(suite.signal_window)
    window_block, window_kept = _fit_block(
        window_header, window_rows, budget=budget, kind="失败窗口",
        total=window_total, ref=suite.failure_window,
    )
    lines = [*window_block]
    cycle_header, cycle_rows = _cycle_detail(suite)
    cycle_total = suite.cycle_records_total or len(suite.cycle_window)
    cycle_block, cycle_kept = _fit_block(
        cycle_header, cycle_rows,
        budget=max(0, budget - _block_len(lines)),
        kind="周期轨迹", total=cycle_total, ref=suite.cycle_trace,
    )
    lines.extend(cycle_block)
    return lines, SuiteAllocation(
        suite=suite.suite, position=suite.position, budget=budget,
        window_rows=window_kept, cycle_rows=cycle_kept,
        window_total=window_total, cycle_total=cycle_total,
        window_ref=suite.failure_window, cycle_ref=suite.cycle_trace,
        truncated=window_kept < window_total or cycle_kept < cycle_total,
    )


def _tail_lines(context: DebugContextV2, suites: Sequence[SuiteEvidence]) -> list[str]:
    lines: list[str] = []
    if context.waveform.available and context.waveform.artifact is not None:
        lines.append(
            f"波形：已采集 vcd（{context.waveform.artifact.checksum[:19]}…）；"
            "本流程不解析波形内容，波形时间与失败 cycle 的对应关系未经验证。"
        )
    else:
        lines.append("波形：未采集（trace_format=none）；不要假设能看到时序细节。")
    already = {note for suite in suites for note in suite.notes}
    for note in context.notes:
        if note and note != context.attribution and note not in already:
            lines.append(f"备注：{note}")
    return lines


def _plan_render(
    context: DebugContextV2, *, total_chars: int
) -> tuple[tuple[SuiteEvidence, ...], list[str], list[str], list[list[str]], list[str], tuple[SuiteAllocation, ...]]:
    """分层预算的确定性计划：先保证第一层，再把剩余预算平均分给各 suite 的详细证据。"""
    suites = _suite_views(context)
    header = _header_lines(context)
    if context.attribution:
        header.append(f"归因：{context.attribution}")
    summaries = [_suite_summary_lines(suite) for suite in suites]
    excluded = _excluded_lines(context)
    layer1 = [*header, *(line for block in summaries for line in block), *excluded]
    tail = _tail_lines(context, suites)
    remaining = total_chars - _block_len(layer1) - _block_len(tail)
    count = len(suites)
    per = remaining // count if count and remaining > 0 else 0
    extra = remaining % count if count and remaining > 0 else 0
    details: list[list[str]] = []
    allocations: list[SuiteAllocation] = []
    for index, suite in enumerate(suites):
        budget = max(0, per + (1 if index < extra else 0))
        lines, allocation = _render_suite_detail(suite, budget=budget)
        details.append(lines)
        allocations.append(allocation)
    return suites, header, layer1, details, tail, tuple(allocations)


def allocate_suites(
    context: DebugContextV2, *, total_chars: int = DEFAULT_CONTEXT_CHARS
) -> tuple[SuiteAllocation, ...]:
    """返回本次渲染的确定性预算分配；重复输入必然得到相同结果。"""
    return _plan_render(context, total_chars=total_chars)[-1]


def render_debug_context(
    context: DebugContextV2, *, total_chars: int = DEFAULT_CONTEXT_CHARS
) -> str:
    """渲染成模型可读文本；只含真实执行数据。

    分层预算（确定性，重复输入必得相同结果）：
    1. 头部 + 每个失败 suite 的身份/失败摘要/两份证据的独立状态 —— 任何预算下都保留；
    2. 剩余预算平均分给各 suite 的详细窗口与周期记录（前若干个 suite 各多 1 字符）；
    3. 每个 suite 的周期记录最多渲染 ``RENDER_CYCLE_ROWS`` 条；
    4. 发生截断时显式声明 原始 / 提供 / 省略 与完整 Artifact 引用。

    预算是**详细证据**的上限，不是强制层的上限：强制层（身份 + 失败摘要 + 证据状态）
    永远不会被裁掉，因此极端情况下返回值可能略长于 ``total_chars``——宁可超预算，
    也不静默删除任何一个失败 suite。
    """
    suites, header, layer1, details, tail, _ = _plan_render(context, total_chars=total_chars)
    lines = [*layer1]
    for block in details:
        lines.extend(block)
    lines.extend(tail)
    text = "\n".join(lines)
    if len(text) <= total_chars:
        return text
    # 强制层本身已超预算：去掉失败用例明细与备注，保留 身份 + 失败摘要 + 两份证据状态
    # 与波形免责行；绝不为了凑预算而删掉任何一个失败 suite。
    tight = [
        *header,
        *(_suite_minimal_line(suite) for suite in suites),
        *_excluded_lines(context),
        *tail,
    ]
    return "\n".join(tight)
