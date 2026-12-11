"""Phase 11 小型公开调试视图；不接入已冻结的 E1.7 prompt/契约。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agent.spec_source import load_spec_yaml
from app.errors import ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, FailureKind
from app.models.specification import DesignSpec
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cycle_trace import CycleRecord, CycleTrace
from app.tools.eda.failure_window import FailureWindow, SignalSample

DESIGNS = frozenset({"fifo", "async_fifo", "apb", "uart", "spi", "axi_lite"})


class AttemptSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    attempt: int = Field(ge=1, le=100)
    kind: FailureKind
    changed_lines: int = Field(ge=0, le=100000)


class PublicRtlRef(BaseModel):
    """不带源文件名、业务 run_id 或 bug 标识的内容引用。"""
    model_config = ConfigDict(extra="forbid", frozen=True)
    alias: Literal["rtl.sv"] = "rtl.sv"
    checksum: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    version: int = Field(ge=1)


class DebugContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    spec: DesignSpec
    rtl_ref: PublicRtlRef
    assertion_failures: tuple[Literal["ASSERTION"], ...] = Field(default=(), max_length=1)
    failure_kind: FailureKind | None = None
    failure_window: tuple[SignalSample, ...] = Field(default=(), max_length=32)
    #: CycleBench 的周期记录（inputs/observed 二分）；与 failure_window 互不代替。
    cycle_records: tuple[CycleRecord, ...] = Field(default=(), max_length=32)
    coverage_gaps: tuple[str, ...] = Field(default=(), max_length=32)
    changed_files: tuple[Literal["rtl.sv"], ...] = Field(default=(), max_length=1)
    previous_attempts: tuple[AttemptSummary, ...] = Field(default=(), max_length=8)
    waveform: Literal["unavailable", "available"] = "unavailable"

    def to_prompt_json(self) -> str:
        return self.model_dump_json(indent=2)


def build_debug_context(
    *, design: str, rtl_ref: ArtifactRef, store: ArtifactStore,
    window: FailureWindow | None = None, trace: CycleTrace | None = None,
    visibility: Literal["visible", "hidden"],
    changed: bool = False, previous_attempts: tuple[AttemptSummary, ...] = (),
    coverage_gaps: tuple[str, ...] = (), waveform_available: bool = False,
) -> DebugContext:
    if design not in DESIGNS or rtl_ref.kind != ArtifactKind.RTL:
        raise ConfigurationError("调试设计或 RTL 引用类型未登记")
    store.verify(rtl_ref)
    spec = load_spec_yaml(repository_root() / "examples" / design / "spec.yaml")
    signals = {port.name for port in spec.ports}
    if design == "fifo":
        signals |= {"count", "wr_ptr", "rd_ptr"}
    # 隐藏运行不向 prompt 提供窗口、失败类别、覆盖缺口或尝试历史。
    public = visibility == "visible" and (window is None or window.visibility == "visible")
    samples = () if not public or window is None else tuple(
        SignalSample(
            cycle=sample.cycle, domain=sample.domain,
            signals={
                key: value for key, value in sample.signals.items() if key in signals
            },
        )
        for sample in window.samples
    )
    # 周期轨迹独立门控：一份证据的可见性不得掩盖另一份。
    records = () if not public or trace is None or trace.visibility != "visible" else tuple(
        CycleRecord(
            cycle=record.cycle,
            inputs={key: value for key, value in record.inputs.items() if key in signals},
            observed={key: value for key, value in record.observed.items() if key in signals},
        )
        for record in trace.cycles
    )
    return DebugContext(
        spec=spec, rtl_ref=PublicRtlRef(checksum=rtl_ref.checksum, version=rtl_ref.version),
        assertion_failures=("ASSERTION",) if public and window is not None
            and window.failure_kind == "ASSERTION" else (),
        failure_kind=FailureKind(window.failure_kind) if public and window is not None else None,
        failure_window=samples,
        cycle_records=records,
        coverage_gaps=tuple(sorted(set(coverage_gaps) & signals))[:32] if public else (),
        changed_files=("rtl.sv",) if changed else (),
        previous_attempts=previous_attempts[-8:] if public else (),
        waveform="available" if public and waveform_available else "unavailable",
    )
