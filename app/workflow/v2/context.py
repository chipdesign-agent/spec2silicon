"""v2 结构化调试上下文：把真实仿真证据收敛成可审计的小数据。

边界（与 Phase 11 的公开调试视图一致，但不复用其模型）：

* 只接受**可见**仿真的失败现场；隐藏运行的窗口一律不进入上下文，也不回喂模型；
* 信号窗口必须来自测试侧记录器写出的 ``failure_context.json``，并按注册表的
  ``public_signals`` 过滤——未登记的内部信号（哪怕是 RTL 里真实存在的）不出现；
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
from app.tools.eda.failure_window import FailureWindow
from app.workflow.v2.contracts import DesignId, FrozenModel, Identifier, Sha256, Visibility
from app.workflow.v2.registry import DesignProfile
from app.workflow.v2.schemas import SimulationEvidenceV2

#: 窗口采样上限（与 ``FailureWindow`` 一致，双保险）
WINDOW_SAMPLE_LIMIT = 32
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
    failure_cycle: int | None = Field(default=None, ge=0)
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
        if self.signal_window:
            if self.failure_window is None or self.failure_cycle is None:
                raise ValueError("有采样时必须保留原始窗口引用与失败 cycle")
            cycles = [sample.cycle for sample in self.signal_window]
            if cycles != sorted(set(cycles)) or cycles[-1] != self.failure_cycle:
                raise ValueError("失败窗口必须有序且以失败采样结尾")
        elif self.failure_cycle is not None:
            raise ValueError("没有采样时不能声明失败 cycle")
        return self


def _load_window(
    profile: DesignProfile,
    store: ArtifactStore,
    evidence: SimulationEvidenceV2,
    visibility: Visibility,
) -> tuple[tuple[SignalWindowSample, ...], int | None, ArtifactRef | None, str]:
    """读取并过滤测试侧窗口；任何不一致都 fail-closed。"""
    ref = evidence.failure_window
    if ref is None:
        return (), None, None, "测试侧未写出失败窗口：没有逐周期信号采样可用"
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
    samples, failure_cycle, window_ref, window_note = _load_window(
        profile, store, evidence, visibility
    )
    waveform = WaveformEvidence(
        available=evidence.waveform is not None,
        artifact=evidence.waveform,
        format="vcd" if evidence.waveform is not None else None,
    )
    notes = tuple(item for item in (attribution.strip(), window_note) if item)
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
        failure_cycle=failure_cycle,
        waveform=waveform,
        attribution=attribution.strip(),
        notes=notes,
    )


def _signal_columns(context: DebugContextV2) -> list[str]:
    names: set[str] = set()
    for sample in context.signal_window:
        names.update(sample.signals)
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
        lines.append("失败窗口（测试侧记录器采样，只含已登记公开信号；十进制、'—' 表示未采到）：")
        lines.append("cycle | " + " | ".join(columns))
        for sample in context.signal_window:
            cells = [
                "—" if sample.signals.get(name) is None else str(sample.signals[name])
                for name in columns
            ]
            lines.append(f"{sample.cycle} | " + " | ".join(cells))
        lines.append(f"失败采样位于 cycle={context.failure_cycle}")
    else:
        lines.append("失败窗口：不可用（没有可用的逐周期采样）")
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
