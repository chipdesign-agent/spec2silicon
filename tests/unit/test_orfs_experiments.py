import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

from app.models.rtl_bundle import text_bundle_digest
from app.security.scope import ResourceScope
from app.tools.eda.orfs import OrfsPPA
from app.tools.eda.orfs_experiments import ExperimentRequest, OrfsExperiment, OrfsPolicy, decide_promotion
from app.tools.eda.orfs_exploration import OrfsObservation, OrfsExplorePreview
from app.verification.orfs_experiment_service import OrfsExperimentService

IMAGE = "orfs@sha256:" + "a" * 64


def plan() -> OrfsExperiment:
    return OrfsExperiment(
        experiment_id="a" * 32,
        scope=ResourceScope.workspace_scope("acme", "chip", "dev", "user:author"),
        actor="user:author", design_id="fifo", revision_id="r1",
        baseline_run_id="b" * 32, verification_run_id="c" * 32,
        verification_manifest_checksum="verification", sandbox_image=IMAGE,
        sandbox_resources={"cpus": "2", "memory": "4g"},
        cohort_digest=text_bundle_digest({"inputs": "frozen", "image": IMAGE}),
        history=(OrfsObservation(
            run_id="b" * 32, core_utilization=40, report_checksum="report", ppa=OrfsPPA(),
            route_drc_violations=0, toolchain_pinned=True,
        ),),
        control_policy=OrfsPolicy(generator="fixed-neighbors"),
        challenger_policy=OrfsPolicy(generator="history-llm", model_identity="test-model"),
        control=(38, 39, 41), challenger=(43, 44, 45), created_at=datetime.now(UTC),
    )


def observations(experiment):
    return tuple(OrfsObservation(
        run_id=trial.run_id, core_utilization=trial.core_utilization,
        report_checksum="native-report", route_drc_violations=0, toolchain_pinned=True, elapsed_seconds=12,
        ppa=OrfsPPA(
            core_area_um2=95 if trial.arm == "challenger" else 100,
            power_total_w=0.1, setup_ws_ns=0.3, hold_ws_ns=0.2,
        ),
    ) for trial in experiment.trials())


def test_promotion_needs_all_pairs_and_no_physical_regression():
    experiment = plan()
    measured = observations(experiment)
    assert decide_promotion(experiment, measured).outcome == "promoted"
    assert decide_promotion(experiment, measured[:-1]).outcome == "blocked"
    challenger = measured[1]
    violated = challenger.model_copy(update={"route_drc_violations": 1})
    assert decide_promotion(experiment, (measured[0], violated, *measured[2:])).outcome == "retained"
    slower = challenger.model_copy(update={"ppa": challenger.ppa.model_copy(update={"setup_ws_ns": 0.2})})
    assert decide_promotion(experiment, (measured[0], slower, *measured[2:])).reason == "paired_regression"


def test_deterministic_challenge_preserves_control_and_reserves_used_points(monkeypatch):
    example = plan()
    store, manager = Mock(), Mock()
    store.champion.return_value = example.control_policy
    store.reserved_utilizations.return_value = {45}
    manager.get_run.return_value = SimpleNamespace(
        design_id=example.design_id, revision_id=example.revision_id, run_id=example.baseline_run_id,
        report=SimpleNamespace(artifacts={"request": "request"}),
    )
    service = OrfsExperimentService(store, manager, Mock(), Mock(), Mock())
    monkeypatch.setattr(service, "_verified_revision", lambda *_: "verified")
    monkeypatch.setattr(service, "read", lambda _: json.dumps({
        "sandbox_image": IMAGE, "sandbox_resources": example.sandbox_resources,
    }).encode())
    def preview(_request, *, client, **_kwargs):
        assert client is None
        return OrfsExplorePreview(
            baseline_run_id=example.baseline_run_id, comparison_certified=True,
            cohort_digest=example.cohort_digest, observations=example.history,
            pareto_run_ids=(), fixed_trials=(38, 39, 41), ai_trials=(),
        )

    monkeypatch.setattr("app.verification.orfs_experiment_service.explore_orfs", preview)
    result = service.start(example.scope, example.design_id, example.actor, ExperimentRequest(
        baseline_run_id=example.baseline_run_id, verification_run_id=example.verification_run_id,
    ), None)
    assert result.control == (38, 39, 41)
    assert result.challenger == (44, 50, 55)
    assert result.challenger_policy.generator == "utilization-ladder"
    assert result.challenger_policy.model_identity is None
    store.create.assert_called_once_with(result)


def test_worker_resumes_missing_trial_and_promotes_only_after_manifest_recheck(monkeypatch):
    experiment = plan()
    measured = {obs.run_id: obs for obs in observations(experiment)}
    baseline = SimpleNamespace(design_id=experiment.design_id, revision_id=experiment.revision_id,
                               run_id=experiment.baseline_run_id)
    records = {baseline.run_id: baseline}
    store, manager = Mock(), Mock()
    store.get.return_value = (experiment, None)
    manager.get_run.side_effect = lambda *, scope, run_id: records.get(run_id)
    service = OrfsExperimentService(store, manager, Mock(), Mock(), Mock())
    launch = Mock()
    monkeypatch.setattr(service, "_launch_trial", launch)
    monkeypatch.setattr(service, "_verified_revision", lambda *_: "verification")
    monkeypatch.setattr("app.verification.orfs_experiment_service._observation",
                        lambda record, read: (measured.get(record.run_id), "frozen", IMAGE))
    first, second, *rest = experiment.trials()
    records[first.run_id] = SimpleNamespace(
        design_id=experiment.design_id, revision_id=experiment.revision_id,
        run_id=first.run_id, status="succeeded",
        params={"experiment_id": experiment.experiment_id, "core_utilization": first.core_utilization},
    )
    service.advance(experiment)
    launch.assert_called_once_with(experiment, baseline, second)
    store.finish.assert_not_called()
    for trial in (second, *rest):
        records[trial.run_id] = SimpleNamespace(
            design_id=experiment.design_id, revision_id=experiment.revision_id,
            run_id=trial.run_id, status="succeeded",
            params={"experiment_id": experiment.experiment_id, "core_utilization": trial.core_utilization},
        )
    service.advance(experiment)
    assert launch.call_count == 1
    assert store.finish.call_args.args[1].outcome == "promoted"
