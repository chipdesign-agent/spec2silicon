"""三个子图的 State 定义（RTL Design / Verification / Debug）。

子图 State 是主图 State 的子集，保证"节点只返回自己更新的字段"，
并且都通过 ``merge_artifacts`` 持有产物引用而非内容。

注意：子图作为节点运行时会把**整个子图 State** 回传给主图，
因此 ``history`` / ``errors`` / ``debug_rounds`` 必须按业务键去重，
否则父图 reducer 会把同一条记录追加两遍。

另外，子图 State 的每个键都必须能被子图在**主图**里接住（否则静默丢弃），
该不变量由 ``app/graph/contract.py`` 与相应单测保证。
"""

from __future__ import annotations

from typing import Annotated, TypedDict

from app.models.artifacts import ArtifactRef
from app.models.diagnostics import FailureContext
from app.models.enums import FailureKind, Phase, RunStatus
from app.models.results import LintSummary, SimulationSummary
from app.models.specification import DesignSpec
from app.state.main import (
    DebugAttempt,
    ErrorRecord,
    HistoryEvent,
    debug_attempt_key,
    error_key,
    history_key,
)
from app.state.reducers import append_unique, merge_artifacts


class RTLDesignState(TypedDict, total=False):
    run_id: str
    phase: Phase
    status: RunStatus
    spec: DesignSpec
    spec_ref: ArtifactRef
    rtl: list[ArtifactRef]
    rtl_relpath: str
    lint: LintSummary
    failure_kind: FailureKind
    artifacts: Annotated[list[ArtifactRef], merge_artifacts]
    history: Annotated[list[HistoryEvent], append_unique(history_key)]
    errors: Annotated[list[ErrorRecord], append_unique(error_key)]
    retries: int
    max_retries: int


class VerificationState(TypedDict, total=False):
    run_id: str
    phase: Phase
    status: RunStatus
    spec: DesignSpec
    rtl: list[ArtifactRef]
    rtl_relpath: str
    testbench: list[ArtifactRef]
    reference_model: ArtifactRef
    testbench_checksum: str
    lint: LintSummary
    simulation: SimulationSummary
    failure_kind: FailureKind
    coverage: ArtifactRef
    failure_context: ArtifactRef
    artifacts: Annotated[list[ArtifactRef], merge_artifacts]
    history: Annotated[list[HistoryEvent], append_unique(history_key)]
    errors: Annotated[list[ErrorRecord], append_unique(error_key)]


class DebugState(TypedDict, total=False):
    run_id: str
    phase: Phase
    status: RunStatus
    spec: DesignSpec
    rtl: list[ArtifactRef]
    rtl_relpath: str
    testbench: list[ArtifactRef]
    testbench_checksum: str
    simulation: SimulationSummary
    failure_kind: FailureKind
    failure_context: ArtifactRef
    debug_context: FailureContext
    debug_rounds: Annotated[list[DebugAttempt], append_unique(debug_attempt_key)]
    artifacts: Annotated[list[ArtifactRef], merge_artifacts]
    history: Annotated[list[HistoryEvent], append_unique(history_key)]
    errors: Annotated[list[ErrorRecord], append_unique(error_key)]
    retries: int
    max_retries: int
    debug_next_action: str