"""统一 DAG 状态机；调度决策只依赖服务端持久状态和已验证的输出。"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from app.errors import ArtifactIntegrityError, ConflictError
from app.workflow.unified.models import RunState, StageEdge, StageKind, StageState, Workflow

TERMINAL_RUNS = frozenset({RunState.PASSED, RunState.FAILED, RunState.BLOCKED, RunState.TIMEOUT, RunState.CANCELED})
TERMINAL_STAGES = frozenset({
    StageState.PASSED, StageState.FAILED, StageState.BLOCKED, StageState.TIMEOUT,
    StageState.CANCELED, StageState.SKIPPED_DEPENDENCY,
})
RETRYABLE_STAGES = frozenset({StageState.FAILED, StageState.BLOCKED, StageState.TIMEOUT})
_LEGACY_MISSING_NATIVE_OUTPUT = "verdict_error:SIMULATION_RESULT_INVALID"


@dataclass(frozen=True)
class StageDecision:
    state: StageState
    reason: str | None = None


@dataclass(frozen=True)
class DagDecision:
    stages: Mapping[str, StageDecision]
    state: RunState


def advance(
    workflow: Workflow, stages: Mapping[str, StageDecision], *,
    verified_outputs: Mapping[str, frozenset[str]], cancel_requested: bool, manifest_published: bool,
) -> DagDecision:
    """计算一次收敛；不执行 Job，不根据容器退出或对象列表判通过。"""
    specs = {stage.stage_id: stage for stage in workflow.stages}
    if specs.keys() != stages.keys() or not verified_outputs.keys() <= specs.keys():
        raise ArtifactIntegrityError("工作流持久阶段与定义不一致")
    incoming: dict[str, list[StageEdge]] = defaultdict(list)
    for edge in workflow.edges:
        incoming[edge.downstream_id].append(edge)
    decisions = dict(stages)
    for stage in workflow.stage_order():
        state = stages[stage].state
        if state is StageState.PASSED:
            required_outputs = {port.name for port in specs[stage].outputs}
            if required_outputs != verified_outputs.get(stage, frozenset()):
                decisions[stage] = StageDecision(StageState.BLOCKED, "stage_evidence_incomplete")
        elif state in TERMINAL_STAGES:
            continue
        elif cancel_requested:
            # 已入队/已领取的阶段，须由调度器在事务内取消或等待控制器确认物理停止。
            if state in {StageState.WAITING, StageState.READY}:
                decisions[stage] = StageDecision(StageState.CANCELED, "run_cancel_requested")
            else:
                decisions[stage] = StageDecision(StageState.CANCELING, "run_cancel_requested")
        elif state is StageState.WAITING:
            edges = incoming[stage]
            missing = next((edge for edge in edges if edge.required
                            and decisions[edge.upstream_id].state in TERMINAL_STAGES
                            and (decisions[edge.upstream_id].state is not StageState.PASSED
                                 or edge.output_name not in verified_outputs.get(edge.upstream_id, ()))), None)
            if missing is not None:
                decisions[stage] = StageDecision(StageState.SKIPPED_DEPENDENCY, f"dependency:{missing.upstream_id}")
            elif all(decisions[edge.upstream_id].state in TERMINAL_STAGES for edge in edges):
                decisions[stage] = StageDecision(StageState.READY)
    states = {decision.state for decision in decisions.values()}
    if not states <= TERMINAL_STAGES:
        if cancel_requested:
            return DagDecision(decisions, RunState.CANCELING)
        if states <= {StageState.WAITING, StageState.READY, StageState.QUEUED}:
            return DagDecision(decisions, RunState.QUEUED)
        return DagDecision(decisions, RunState.RUNNING)
    if cancel_requested:
        return DagDecision(decisions, RunState.CANCELED)
    required = {decisions[key].state for key, spec in specs.items() if spec.required_for_run}
    for failures, result in (
        ({StageState.FAILED}, RunState.FAILED),
        ({StageState.TIMEOUT}, RunState.TIMEOUT),
        ({StageState.BLOCKED, StageState.SKIPPED_DEPENDENCY}, RunState.BLOCKED),
        ({StageState.CANCELED}, RunState.CANCELED),
    ):
        if required & failures:
            return DagDecision(decisions, result)
    return DagDecision(decisions, RunState.PASSED if manifest_published else RunState.RUNNING)


def reopen_after_retry(
    workflow: Workflow, stages: Mapping[str, StageDecision], stage_id: str, *,
    current_attempt: int, cancel_requested: bool,
) -> dict[str, StageDecision]:
    """重开一个有失败终态的原 Job，以及只因依赖而未运行的下游。"""
    stage = next((entry for entry in workflow.stages if entry.stage_id == stage_id), None)
    previous = stages.get(stage_id)
    if stage is None or previous is None or cancel_requested or previous.state not in RETRYABLE_STAGES:
        raise ConflictError("当前阶段不可重试")
    # Before native Worker failures had their own exit code, the missing synthesis
    # output was classified as missing simulation evidence. Allow one repair
    # attempt on those historical Jobs without editing the pinned workflow.
    repair = (stage.kind is StageKind.SYNTHESIS and previous.state is StageState.BLOCKED
              and previous.reason == _LEGACY_MISSING_NATIVE_OUTPUT and current_attempt == stage.max_attempts)
    if not (1 <= current_attempt < stage.max_attempts or repair):
        raise ConflictError("当前阶段的重试预算已用完")
    descendants = {stage_id}
    outgoing: dict[str, set[str]] = defaultdict(set)
    for edge in workflow.edges:
        outgoing[edge.upstream_id].add(edge.downstream_id)
    result = dict(stages)
    for key in workflow.stage_order():
        if key not in descendants:
            continue
        descendants.update(outgoing[key])
        if key == stage_id or stages[key].state is StageState.SKIPPED_DEPENDENCY:
            result[key] = StageDecision(StageState.WAITING)
    return result
