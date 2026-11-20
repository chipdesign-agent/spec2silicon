"""主图 State。

约束（AGENTS.md）：
* 只存结构化小数据；RTL / 日志 / 波形一律存 :class:`ArtifactRef`；
* 节点只返回要更新的字段，因此 TypedDict 使用 ``total=False``；
* ``artifacts`` / ``history`` / ``errors`` / ``debug_rounds`` 用追加 reducer；
* ``retries`` 直接数 retry 次数（0 起，每真正回到验证一次 +1），
  ``max_retries`` 是允许的重试次数——不再用“决策数”间接表达预算。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, TypedDict

from pydantic import BaseModel, ConfigDict, Field

from app.models.artifacts import ArtifactRef
from app.models.diagnostics import FailureContext
from app.models.enums import FailureKind, IsolationMode, LLMMode, Phase, RunStatus
from app.models.results import EnvironmentReport, LintSummary, SimulationSummary
from app.models.specification import DesignSpec
from app.state.reducers import append_unique, merge_artifacts


class HistoryEvent(BaseModel):
    """一次可审计的状态变化。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    node: str
    phase: Phase
    summary: str
    refs: tuple[str, ...] = ()

    def to_line(self) -> str:
        return f"{self.ts.isoformat()} [{self.phase.name}] {self.node}: {self.summary}"


class ErrorRecord(BaseModel):
    """结构化错误（不放 traceback 全文，避免 State 膨胀）。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    message: str
    kind: FailureKind = FailureKind.TOOL_ERROR
    node: str = ""
    phase: Phase | None = None
    context: dict[str, str] = Field(default_factory=dict)
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DebugAttempt(BaseModel):
    """Debug 子图的一轮决策（Phase 3 起记录现场，Phase 5 起含修复）。"""

    model_config = ConfigDict(extra="forbid")

    debug_round: int = Field(ge=1, description="第几轮 debug 决策（1 起，与 retry 次数分开计）")
    hypothesis: str
    failure_kind: FailureKind
    rtl_ref: ArtifactRef | None = None
    simulation: SimulationSummary | None = None
    testbench_checksum: str | None = Field(
        default=None, description="用于断言 Debug 阶段未修改测试文件（红线 4）"
    )
    accepted: bool = False
    next_action: str = ""


def history_key(event: HistoryEvent) -> str:
    return f"{event.ts.isoformat()}|{event.node}|{event.summary}"


def error_key(record: ErrorRecord) -> str:
    return f"{record.ts.isoformat()}|{record.code}|{record.node}"


def debug_attempt_key(attempt: DebugAttempt) -> str:
    return f"{attempt.debug_round}|{attempt.hypothesis}|{attempt.next_action}"


class MainState(TypedDict, total=False):
    # 运行标识
    run_id: str
    requirement: str
    phase: Phase
    status: RunStatus

    # 规格与设计产物（只存引用）
    spec: DesignSpec
    spec_ref: ArtifactRef
    rtl: list[ArtifactRef]
    rtl_relpath: str
    testbench: list[ArtifactRef]
    reference_model: ArtifactRef
    testbench_checksum: str

    # 执行结果
    lint: LintSummary
    simulation: SimulationSummary
    failure_kind: FailureKind
    failure_context: ArtifactRef
    debug_context: FailureContext
    coverage: ArtifactRef
    report: ArtifactRef
    environment: EnvironmentReport
    isolation: IsolationMode
    llm_mode: LLMMode

    # 追加型集合（子图作为节点时将整个子图 State 回传，所以必须按业务键去重）
    artifacts: Annotated[list[ArtifactRef], merge_artifacts]
    history: Annotated[list[HistoryEvent], append_unique(history_key)]
    errors: Annotated[list[ErrorRecord], append_unique(error_key)]
    debug_rounds: Annotated[list[DebugAttempt], append_unique(debug_attempt_key)]

    # 控制位：retries 直接数"真正发生的 retry 次数"（不是决策次数）
    retries: int
    max_retries: int
    debug_next_action: str


def new_run_id(prefix: str = "run") -> str:
    """生成可读且唯一的 run_id（时间戳 + 短随机）。"""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{prefix}-{stamp}-{uuid.uuid4().hex[:6]}"


def initial_state(
    requirement: str,
    *,
    run_id: str | None = None,
    phase: Phase = Phase.PHASE_1,
    isolation: IsolationMode = IsolationMode.NONE,
    llm_mode: LLMMode = LLMMode.REPLAY,
    max_retries: int = 2,
) -> MainState:
    """构造主图初始 State。"""
    if not requirement.strip():
        raise ValueError("requirement 不能为空")
    if max_retries < 0:
        raise ValueError("max_retries 不能为负数")
    return MainState(
        run_id=run_id or new_run_id(),
        requirement=requirement.strip(),
        phase=phase,
        status=RunStatus.PENDING,
        isolation=isolation,
        llm_mode=llm_mode,
        retries=0,
        max_retries=max_retries,
        artifacts=[],
        history=[],
        errors=[],
        debug_rounds=[],
    )
