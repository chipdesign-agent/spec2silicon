"""优化契约与确定性评价；测试数据不构成工具执行证据。"""

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.agent.physical_optimization import build_optimization_graph
from app.errors import InvalidRequestError
from app.tools.eda.orfs import OrfsPPA
from app.tools.eda.physical_optimization_evaluation import Observation, evaluate
from app.verification.physical_optimization_models import Budget, Candidate, Session, SessionRequest, Targets
from app.verification.physical_optimization_service import PhysicalOptimizationService

SHA = "sha256:" + "a" * 64


def observation(**kwargs):
    params = dict(
        run_id="a" * 32,
        revision_id="b" * 32,
        status="succeeded",
        comparison_key=SHA,
        report_checksum=SHA,
        elapsed_seconds=100,
        route_drc=0,
        ppa=OrfsPPA(instance_area_um2=100, power_total_w=1, setup_ws_ns=1, hold_ws_ns=1, flow_error_count=0),
    )
    params.update(kwargs)
    return Observation(**params)


@pytest.mark.parametrize(
    "objective,metric,value",
    [
        ("area", "instance_area_um2", 97),
        ("power", "power_total_w", 0.97),
        ("timing", "setup_ws_ns", 1.1),
        ("balanced", "instance_area_um2", 97),
    ],
)
def test_targets_use_independent_metric_and_never_signoff(objective, metric, value):
    base = observation()
    changes = {metric: value}
    if objective == "timing":
        changes["hold_ws_ns"] = 1.1
    candidate = observation(ppa=base.ppa.model_copy(update=changes))
    result = evaluate(base, candidate, Targets(objective=objective))
    assert result["improved"] is True
    assert result["signoff"] is False


@pytest.mark.parametrize("field,value", [("power_total_w", None), ("flow_error_count", None)])
def test_missing_metrics_do_not_become_zero_or_success(field, value):
    base = observation()
    result = evaluate(base, observation(ppa=base.ppa.model_copy(update={field: value})), Targets())
    assert result["targets_met"] is None
    assert result["outcome"] == "unknown"


def test_cross_revision_diagnostics_cannot_claim_comparable_gain():
    result = evaluate(observation(), observation(comparison_key="sha256:" + "c" * 64), Targets())
    assert result["outcome"] == "not_comparable"
    assert result["improved"] is None


def test_recovery_without_successful_baseline_is_not_ppa_improvement():
    result = evaluate(observation(status="failed", ppa=None), observation(), Targets())
    assert result["outcome"] == "feasibility_recovered"
    assert result["improved"] is None


@pytest.mark.parametrize("changes", [{"power_total_w": 1.1}, {"hold_ws_ns": -0.01}, {"flow_error_count": 1}])
def test_area_gain_never_overrides_physical_gates(changes):
    base = observation()
    candidate = observation(ppa=base.ppa.model_copy(update={"instance_area_um2": 90, **changes}))
    result = evaluate(base, candidate, Targets(objective="area"))
    assert result["improved"] is not True


def test_hard_budget_is_reported_separately():
    result = evaluate(observation(), observation(), Targets(instance_area_max_um2=50))
    assert result["targets_met"] is False


@pytest.mark.parametrize(
    "kwargs", [{"rounds": 4}, {"orfs_runs": 7}, {"model_calls_per_round": 5}, {"wall_seconds": 86401}]
)
def test_budget_cannot_expand(kwargs):
    with pytest.raises(ValidationError):
        Budget(**kwargs)


def candidate(**changes):
    params = dict(
        candidate_id="trial-a",
        kind="utilization",
        rationale="Evidence-bound change",
        risk="Timing tradeoff",
        validation="Check native reports",
        evidence_ids=("a" * 32,),
        core_utilization=45,
    )
    return Candidate(**(params | changes))


@pytest.mark.parametrize(
    "changes", [{"core_utilization": 66}, {"kind": "rtl"}, {"clock_period_ns": 20}, {"rtl_path": "../bad"}]
)
def test_candidate_rejects_out_of_scope_changes(changes):
    with pytest.raises(ValidationError):
        candidate(**changes)


def test_graph_stops_before_tools_when_pending():
    steps = []
    actions = {
        name: lambda state, n=name: steps.append(n) or {"pending": n == "preflight"}
        for name in ("preflight", "derive_verify", "orfs", "evaluate", "recap")
    }
    graph = build_optimization_graph(analyzing=False, actions=actions)
    graph.invoke({"session": None, "pending": False})
    assert steps == ["preflight"]


def test_noop_parameter_candidate_rejected():
    service = PhysicalOptimizationService(
        store=Mock(),
        manager=Mock(),
        artifacts=Mock(),
        runs=Mock(),
        manifests=Mock(),
        model_for=Mock(),
        authorize=Mock(),
    )
    now = datetime.now(UTC)
    session = Session(
        session_id="a" * 32,
        scope_key="s",
        design_id="b" * 32,
        actor="user:fixture",
        request=SessionRequest(baseline_run_id="a" * 32),
        model={},
        created_at=now,
        updated_at=now,
    )
    with pytest.raises(InvalidRequestError):
        service.check_candidate(None, session, candidate(), {"frozen": {"core_utilization": 45}})
