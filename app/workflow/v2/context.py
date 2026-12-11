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
from typing import Literal, Self

from pydantic import Field, ValidationError, model_validator

from app.errors import ConfigurationError, StateContractError
from app.models.artifacts import ArtifactRef
from app.models.diagnostics import FailedTest
from app.models.enums import ArtifactKind, FailureKind, Verdict
from app.models.results import SimulationCounts
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cycle_trace import CycleTrace
from app.tools.eda.failure_window import FailureWindow
from app.workflow.v2.contracts import DesignId, FrozenModel, Identifier, Sha256, Visibility
from app.workflow.v2.registry import DesignProfile
from app.workflow.v2.schemas import SimulationEvidenceV2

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
) -> tuple[tuple[SignalWindowSample, ...], int | None, ArtifactRef | None, str]:
    """读取并过滤测试侧窗口；任何不一致都 fail-closed。"""
    ref = evidence.failure_window
    if ref is None:
        return (), None, None, _absent_note(
            "FailureWindow 现场不可用", "failure_context.json", evidence.failure_window_error
        )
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
        return (), None, ref, "失败窗口没有任何已登记公开信号：采样已丢弃"
    note = (
        f"失败窗口来自测试侧记录器：{len(samples)} 个采样，"
        f"失败 cycle={window.failure_cycle}"
    )
    return samples, window.failure_cycle, ref, note


def _load_cycle_trace(
    profile: DesignProfile,
    store: ArtifactStore,
    evidence: SimulationEvidenceV2,
    visibility: Visibility,
) -> tuple[tuple[CycleWindowSample, ...], int | None, ArtifactRef | None, str]:
    """读取并过滤 CycleBench 周期轨迹；契约不一致直接 fail-closed。"""
    ref = evidence.cycle_trace
    if ref is None:
        return (), None, None, _absent_note(
            "周期轨迹不可用", "cycle_trace.json", evidence.cycle_trace_error
        )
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
        return (), None, ref, "周期轨迹没有任何已登记公开信号：记录已丢弃"
    note = (
        f"周期轨迹来自 CycleBench：{len(records)} 条记录，"
        f"失败 cycle={trace.failure_cycle}"
    )
    return records, trace.failure_cycle, ref, note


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
    """收集一次可见失败的上下文；隐藏运行直接拒绝。"""
    if visibility != "visible":
        raise ConfigurationError(
            "隐藏运行不构建调试上下文（失败现场不回喂模型）", visibility=visibility
        )
    samples, window_cycle, window_ref, window_note = _load_window(
        profile, store, evidence, visibility
    )
    # 两套证据独立读取：一份缺失不得影响另一份，也不得把一份的结论套到另一份上。
    # failure_cycle 继续只表示 FailureWindow 的锚点；CycleBench 序号单独存字段。
    records, trace_cycle, trace_ref, trace_note = _load_cycle_trace(
        profile, store, evidence, visibility
    )
    waveform = WaveformEvidence(
        available=evidence.waveform is not None,
        artifact=evidence.waveform,
        format="vcd" if evidence.waveform is not None else None,
    )
    notes = tuple(
        item for item in (attribution.strip(), window_note, trace_note) if item
    )
    return DebugContextV2(
        design=profile.design,
        visibility=visibility,
        attempt=attempt,
        rtl_checksum=rtl_checksum,
        bundle_digest=evidence.bundle_digest,
        verification_digest=evidence.verification_digest,
        suite=evidence.suite,
        verdict=Verdict.FAIL,
        failure_kind=FailureKind.SIMULATION_MISMATCH,
        counts=SimulationCounts(
            tests=evidence.tests, failures=evidence.failures, skipped=evidence.skipped
        ),
        failed_tests=tuple(failed_tests)[:64],
        results_xml=evidence.results_xml,
        execution=evidence.execution,
        log=log,
        failure_window=window_ref,
        signal_window=samples,
        cycle_trace=trace_ref,
        cycle_window=records,
        failure_cycle=window_cycle,
        cycle_failure_cycle=trace_cycle,
        waveform=waveform,
        attribution=attribution.strip(),
        notes=notes,
    )


def _signal_columns(context: DebugContextV2) -> list[str]:
    names: set[str] = set()
    for sample in context.signal_window:
        names.update(sample.signals)
    return sorted(names)


def _cycle_columns(records: tuple[CycleWindowSample, ...], field: str) -> list[str]:
    names: set[str] = set()
    for record in records:
        names.update(getattr(record, field))
    return sorted(names)


def render_debug_context(
    context: DebugContextV2, *, total_chars: int = DEFAULT_CONTEXT_CHARS
) -> str:
    """渲染成模型可读文本；只含真实执行数据，且长度有上限。"""
    lines = [
        f"第 {context.attempt + 1} 轮仿真失败：verdict={context.verdict.value}，"
        f"kind={context.failure_kind.value}，visibility={context.visibility}",
        f"计数：tests={context.counts.tests} failures={context.counts.failures} "
        f"skipped={context.counts.skipped}",
        f"被测 RTL checksum：{context.rtl_checksum}",
        f"完整工程身份：{context.bundle_digest or 'legacy/unknown'}；suite={context.suite or 'legacy/unknown'}",
        f"验证依赖身份：{context.verification_digest or 'legacy/unknown'}",
    ]
    if not context.failed_tests:
        lines.append("失败用例：（results.xml 未给出用例名，请按计数与规格逐条核对）")
    else:
        lines.append("失败用例（名字与消息均来自真实 results.xml）：")
        for test in context.failed_tests:
            message = " ".join(test.message_head.split())[:_MESSAGE_CHARS]
            lines.append(f"- {test.name}（{test.kind}）：{message or '（无消息）'}")
    if context.attribution:
        lines.append(f"归因：{context.attribution}")
    if context.signal_window:
        columns = _signal_columns(context)
        lines.append("失败窗口（FailureRecorder 采样，只含已登记公开信号；十进制、'—' 表示未采到）：")
        lines.append("cycle | " + " | ".join(columns))
        for sample in context.signal_window:
            cells = [
                "—" if sample.signals.get(name) is None else str(sample.signals[name])
                for name in columns
            ]
            lines.append(f"{sample.cycle} | " + " | ".join(cells))
        lines.append(f"失败采样位于 cycle={context.failure_cycle}")
    else:
        # 只说 FailureWindow；不得据此声称整个失败现场没有信号采样。
        lines.append("失败窗口（FailureWindow 契约）：不可用；不代表周期轨迹也不存在。")
    if context.cycle_window:
        input_columns = _cycle_columns(context.cycle_window, "inputs")
        observed_columns = _cycle_columns(context.cycle_window, "observed")
        rows = context.cycle_window[-RENDER_CYCLE_ROWS:]
        lines.append(
            "周期轨迹（CycleBench，只含已登记公开信号；cycle 是测试侧自增序号，"
            "与波形时间轴无对应关系）："
        )
        if len(context.cycle_window) > len(rows):
            lines.append(
                f"（早先 {len(context.cycle_window) - len(rows)} 条未列出，"
                "全量见 cycle_trace Artifact）"
            )
        lines.append(
            f"cycle | in[{', '.join(input_columns) or '—'}] | "
            f"obs[{', '.join(observed_columns) or '—'}]"
        )
        for record in rows:
            cells_in = ", ".join(
                f"{name}={record.inputs[name]}" for name in input_columns if name in record.inputs
            )
            cells_obs = ", ".join(
                f"{name}={record.observed[name]}"
                for name in observed_columns
                if name in record.observed
            )
            lines.append(f"{record.cycle} | in[{cells_in or '—'}] | obs[{cells_obs or '—'}]")
        if context.cycle_failure_cycle is not None:
            lines.append(
                f"失败周期位于 cycle={context.cycle_failure_cycle}（测试侧序号，未映射到波形时间）。"
            )
    elif context.cycle_trace is not None:
        # 文件已在、但公开信号过滤后无可用记录：说清是轨迹自身不可解读，不抹掉引用。
        lines.append("周期轨迹（CycleTrace 契约）：已归档但无已登记公开信号，未进入上下文。")
    else:
        lines.append("周期轨迹（CycleTrace 契约）：不可用；不代表失败窗口也不存在。")
    if context.waveform.available and context.waveform.artifact is not None:
        lines.append(
            f"波形：已采集 vcd（{context.waveform.artifact.checksum[:19]}…）；"
            "本流程不解析波形内容，波形时间与失败 cycle 的对应关系未经验证。"
        )
    else:
        lines.append("波形：未采集（trace_format=none）；不要假设能看到时序细节。")
    for note in context.notes:
        if note and note != context.attribution:
            lines.append(f"备注：{note}")
    return "\n".join(lines)[:total_chars]
