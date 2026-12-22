"""统一运行合同：固定图、端口类型和批准配置。"""

import pytest
from pydantic import ValidationError

from app.errors import ConflictError
from app.models.design_snapshot import RunConfigOverrides, ToolchainProfile
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.workflow.unified.models import (
    LaunchSpec,
    Port,
    RunState,
    StageEdge,
    StageKind,
    StageSpec,
    StageState,
    Workflow,
)
from app.workflow.unified.outbox import intent_for
from app.workflow.unified.state import StageDecision, advance, reopen_after_retry


def spec() -> LaunchSpec:
    return LaunchSpec(
        runtime_profile="managed", runtime_profile_version=1, approved_toolchain=ToolchainProfile(),
        approved_resources=ResourceRequest(cpus=1, memory_mib=1024, timeout_s=30),
        requested_resources=ResourceRequest(cpus=2, memory_mib=2048, timeout_s=60),
    )


def workflow() -> Workflow:
    report = Port(name="report", artifact_type="lint_report")
    return Workflow(workflow_id="verify", version=1, stages=(
        StageSpec(stage_id="synthesis", kind=StageKind.SYNTHESIS, inputs=(report,)),
        StageSpec(stage_id="lint", kind=StageKind.LINT, outputs=(report,)),
        StageSpec(stage_id="formal", kind=StageKind.FORMAL, required_for_run=False),
    ), edges=(
        StageEdge(upstream_id="lint", downstream_id="synthesis", output_name="report", input_name="report"),
    ))


def test_workflow_order_and_checksum_are_deterministic() -> None:
    graph = workflow()
    assert graph.stage_order() == ("formal", "lint", "synthesis")
    rebuilt = Workflow.model_validate(graph.definition())
    assert rebuilt.checksum == graph.checksum
    assert rebuilt.stage_order() == graph.stage_order()
    assert Workflow.model_validate({**graph.definition(), "version": 2}).checksum != graph.checksum


@pytest.mark.parametrize("defect", ["cycle", "type", "duplicate", "missing", "dangling"])
def test_workflow_rejects_invalid_graph(defect: str) -> None:
    graph = workflow().definition()
    if defect == "cycle":
        lint = graph["stages"][1]
        lint["inputs"] = lint["outputs"]
        graph["edges"].append({**graph["edges"][0], "upstream_id": "lint", "downstream_id": "lint"})
    elif defect == "type":
        graph["stages"][2]["inputs"][0]["artifact_type"] = "netlist"
    elif defect == "duplicate":
        graph["edges"].append(graph["edges"][0])
    elif defect == "missing":
        graph["edges"].clear()
    else:
        graph["edges"][0]["upstream_id"] = "not-registered"
    with pytest.raises(ValidationError, match="循环依赖" if defect == "cycle" else "依赖"):
        Workflow.model_validate(graph)


@pytest.mark.parametrize("defect", ["observation", "llm", "wrong_target", "invalid_approval"])
def test_launch_spec_does_not_accept_unapproved_configuration(defect: str) -> None:
    payload = spec().model_dump()
    if defect == "observation":
        payload["approved_toolchain"]["observed"] = True
    elif defect == "llm":
        payload["overrides"]["llm_mode"] = "live"
    elif defect == "wrong_target":
        payload["overrides"]["execution_target"] = "another@verilator"
    else:
        payload["approved_resources"]["cpus"] = 3
    with pytest.raises(ValidationError):
        LaunchSpec.model_validate(payload)


def test_binding_pins_approved_toolchain_and_revision_configuration_does_not_change() -> None:
    approved = spec()
    assert approved.overrides == RunConfigOverrides()
    assert approved.binding_overrides().toolchain == approved.approved_toolchain
    assert approved.binding_overrides().execution_target == approved.approved_toolchain.execution_target


def test_required_evidence_blocks_descendants_but_not_independent_branch() -> None:
    stages = {"lint": StageDecision(StageState.PASSED), "formal": StageDecision(StageState.READY),
              "synthesis": StageDecision(StageState.WAITING)}
    rejected = advance(workflow(), stages, verified_outputs={}, cancel_requested=False, manifest_published=False)
    assert rejected.stages["lint"].state is StageState.BLOCKED
    assert rejected.stages["synthesis"].state is StageState.SKIPPED_DEPENDENCY
    assert rejected.stages["formal"].state is StageState.READY
    assert rejected.state is RunState.RUNNING
    accepted = advance(workflow(), stages, verified_outputs={"lint": frozenset({"report"})},
                       cancel_requested=False, manifest_published=False)
    assert accepted.stages["synthesis"].state is StageState.READY


def test_run_success_requires_manifest_and_cancel_waits_for_active_job() -> None:
    graph = workflow()
    passed = {stage.stage_id: StageDecision(StageState.PASSED) for stage in graph.stages}
    outputs = {"lint": frozenset({"report"})}
    assert advance(graph, passed, verified_outputs=outputs, cancel_requested=False,
                   manifest_published=False).state is RunState.RUNNING
    assert advance(graph, passed, verified_outputs=outputs, cancel_requested=False,
                   manifest_published=True).state is RunState.PASSED
    active = {"lint": StageDecision(StageState.RUNNING), "formal": StageDecision(StageState.QUEUED),
              "synthesis": StageDecision(StageState.WAITING)}
    cancel = advance(graph, active, verified_outputs={}, cancel_requested=True, manifest_published=False)
    assert cancel.state is RunState.CANCELING
    assert cancel.stages["synthesis"].state is StageState.CANCELED
    assert cancel.stages["formal"].state is StageState.CANCELING
    assert cancel.stages["lint"].state is StageState.CANCELING


def test_retry_reopens_only_failed_job_and_skipped_descendants() -> None:
    raw = workflow().definition()
    raw["stages"][1]["max_attempts"] = 2
    graph = Workflow.model_validate(raw)
    stages = {"lint": StageDecision(StageState.FAILED), "formal": StageDecision(StageState.PASSED),
              "synthesis": StageDecision(StageState.SKIPPED_DEPENDENCY)}
    retry = reopen_after_retry(graph, stages, "lint", current_attempt=1, cancel_requested=False)
    assert retry["formal"] == stages["formal"]
    assert retry["synthesis"].state is StageState.WAITING
    assert retry["lint"].state is StageState.WAITING
    with pytest.raises(ConflictError):
        reopen_after_retry(graph, stages, "lint", current_attempt=2, cancel_requested=False)
    with pytest.raises(ConflictError):
        reopen_after_retry(graph, stages, "lint", current_attempt=1, cancel_requested=True)


def test_exhausted_synthesis_can_retry_once_after_repairing_legacy_worker_output() -> None:
    raw = workflow().definition()
    next(stage for stage in raw["stages"] if stage["stage_id"] == "synthesis")["max_attempts"] = 2
    graph = Workflow.model_validate(raw)
    old = StageDecision(StageState.BLOCKED, "verdict_error:SIMULATION_RESULT_INVALID")
    stages = {"lint": StageDecision(StageState.PASSED), "formal": StageDecision(StageState.PASSED), "synthesis": old}
    retry = reopen_after_retry(graph, stages, "synthesis", current_attempt=2, cancel_requested=False)
    assert retry == {**stages, "synthesis": StageDecision(StageState.WAITING)}
    with pytest.raises(ConflictError):
        reopen_after_retry(graph, stages, "synthesis", current_attempt=3, cancel_requested=False)
    stages["synthesis"] = StageDecision(StageState.BLOCKED, "TOO_LARGE")
    with pytest.raises(ConflictError):
        reopen_after_retry(graph, stages, "synthesis", current_attempt=2, cancel_requested=False)


def test_dispatch_identity_is_stable_but_scoped_to_run_and_stage() -> None:
    scope = ResourceScope(level="workspace", tenant="org", project="prj", workspace="ws", owner="user:alice")
    peer = scope.model_copy(update={"workspace": "other"})
    first = intent_for(scope, "0" * 32, "lint")
    assert first == intent_for(scope, "0" * 32, "lint")
    assert len({first.job_id, intent_for(scope, "0" * 32, "formal").job_id,
                intent_for(scope, "1" * 32, "lint").job_id, intent_for(peer, "0" * 32, "lint").job_id}) == 4
