"""Run a bounded ORFS job for the verified replacement RISC-V revision."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.seed_rtl_playground import container_info  # noqa: E402

DESIGN = "448e4bc4563f4c6d82ee497fa9ef75cf"
REVISION = "1f4114c3fdc14df5a1085a8450f6b369"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", required=True, type=Path)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--run", action="store_true", help="Run the Sky130 baseline")
    operation.add_argument("--verify", action="store_true", help="Submit Aster to the managed worker")
    operation.add_argument("--experiment", nargs=2, metavar=("BASELINE", "VERIFICATION"))
    operation.add_argument("--status", action="store_true")
    parser.add_argument("--fresh-baseline", action="store_true")
    parser.add_argument("--deterministic", action="store_true", help="Use the fixed utilization ladder challenger")
    args = parser.parse_args()
    path = args.instance.resolve()
    if path.parent.parent != ROOT / "scratch" or path.name != "instance.json":
        raise ValueError("Expected a scratch instance")
    instance = json.loads(path.read_text(encoding="utf-8"))
    suffix = instance["suffix"]
    if (not re.fullmatch(r"[0-9a-f]{12}", suffix) or instance["scope"] != ["local", "default", "dev"]
            or instance["api"] != "http://127.0.0.1:8101"
            or instance["containers"] != {"mysql": f"cda-uni-mysql-{suffix}", "minio": f"cda-uni-minio-{suffix}"}
            or instance["schema"] != f"cda_unified_scratch_{suffix}"
            or instance["bucket"] != f"cda-unified-scratch-{suffix}"):
        raise ValueError("Unexpected workspace")
    mysql, minio = (container_info(instance["containers"][name]) for name in ("mysql", "minio"))
    sql, obj = mysql["NetworkSettings"]["Ports"]["3306/tcp"][0], minio["NetworkSettings"]["Ports"]["9000/tcp"][0]
    if sql["HostIp"] != "127.0.0.1" or obj["HostIp"] != "127.0.0.1":
        raise ValueError("Expected loopback bindings")
    def env(info: dict) -> dict[str, str]:
        return dict(item.split("=", 1) for item in info["Config"]["Env"] if "=" in item)
    active = subprocess.run(["docker", "ps", "--filter", "label=cda.managed=1", "--format", "{{.Names}}"],
                            check=True, capture_output=True, text=True).stdout.splitlines()
    if args.run and active:
        raise ValueError("Managed EDA containers are already active")
    image = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", "cda-eda:phase12-demo"],
        check=True, capture_output=True, text=True, timeout=15,
    ).stdout.strip()
    os.environ.update(EDA_ISOLATION="docker", EDA_DOCKER_IMAGE=image,
                      EDA_DOCKER_CPUS="2", EDA_DOCKER_MEMORY="4096m", EDA_DOCKER_PIDS_LIMIT="512",
                      CDA_WORK_DIR=str(path.parent / "aster-replacement-orfs-work"))
    from app.design.ledger import RevisionLedgerStore
    from app.design.ledger_service import RevisionLedgerService
    from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
    from app.persistence.db_profiles import DatabaseProfile
    from app.persistence.orfs_run_store import OrfsRunStore
    from app.persistence.platform_db import PlatformDatabase, PlatformSettings
    from app.persistence.space_store import SpaceAdminStore
    from app.storage.artifact_store import ArtifactStore
    from app.storage.minio_backend import MinioArtifactBackend, MinioSettings
    from app.tools.eda.orfs_manager import OrfsRunManager, _default_runner_factory

    profile = DatabaseProfile.SCRATCH
    cfg = dict(host="127.0.0.1", port=int(sql["HostPort"]), user="root",
               password=env(mysql)["MYSQL_ROOT_PASSWORD"], database=instance["schema"])
    db = PlatformDatabase(PlatformSettings(**cfg, profile=profile))
    scope = SpaceAdminStore(db).resolve_workspace(*instance["scope"])
    backend = MinioArtifactBackend(MinioSettings(f"127.0.0.1:{obj['HostPort']}", env(minio)["MINIO_ROOT_USER"],
        env(minio)["MINIO_ROOT_PASSWORD"], instance["bucket"], profile=profile))
    artifacts = ArtifactStore(path.parent / "artifacts" / "cache",
        index=MySQLArtifactIndex(MySQLSettings(**cfg, table="artifacts", profile=profile)), backend=backend)
    ledger = RevisionLedgerService(RevisionLedgerStore(db), artifacts)
    snapshot = ledger.read_revision(scope=scope, revision_id=REVISION)
    if snapshot.revision.design_id != DESIGN or snapshot.body.top_module != "aster_rv32im":
        raise ValueError("Unexpected revision")
    file = next(item for item in snapshot.body.files if item.path == "rtl/aster_rv32im.sv")
    store = OrfsRunStore(db)
    recent = store.list_recent(scope=scope, limit=200)
    from app.persistence.orfs_experiment_store import OrfsExperimentStore
    from app.scheduling.quota import QuotaStore
    from app.storage.unified_artifacts import UnifiedArtifactBytes
    from app.workflow.unified.manifest import RunManifestStore
    from app.workflow.unified.profiles import ManagedRunSubmission
    from app.workflow.unified.runs import LogicalRunStore, RunService

    runs = LogicalRunStore(db)
    experiments = OrfsExperimentStore(db)
    actor = scope.owner
    if not actor:
        raise ValueError("Expected an owned workspace")
    if args.verify:
        from datetime import UTC, datetime

        from app.storage.artifact_store import sha256_of
        from app.verification.plan_models import PlanAsset, PlanAssets, PlanInputPin, StageProvider
        from app.verification.profile_models import SimulatorProfileSpec
        from app.verification.profile_service import SimulatorProfileService
        from app.verification.profile_store import SimulatorProfileStore
        from app.verification.registry import managed_visible_suite
        from app.verification.task_models import VerificationPlanBody
        from app.verification.task_service import VerificationTaskService
        from app.verification.task_store import VerificationTaskStore
        from app.verification.workflow_store import VerificationWorkflowStore
        from app.verification.workflow_models import WorkflowGraph
        from app.verification.workflow_service import VerificationWorkflowService
        from app.workflow.unified.input_pin_store import RunInputPinStore
        from app.workflow.unified.profiles import DEFAULT_RESOURCES
        from app.workflow.unified.published_service import PublishedPlanService

        task_store = VerificationTaskStore(db)
        runs = LogicalRunStore(db, verification_tasks=task_store)
        tasks = VerificationTaskService(task_store, RevisionLedgerStore(db),
                                        workflow_keys={("managed-simulation", 1)})
        plans = VerificationWorkflowStore(db)
        now = datetime.now(UTC)
        body = VerificationPlanBody(profile="managed-simulation", profile_version=1,
                                    resources=DEFAULT_RESOURCES, accept_clamp=True)
        task_key = "aster-sky130-paired-verification"
        existing = next((item for item in tasks.list(scope=scope, design_id=DESIGN, limit=100)
                         if item.task.task_key == task_key), None)
        if existing is None:
            task, plan = tasks.create(scope=scope, design_id=DESIGN, task_key=task_key,
                                      name="Aster RV32IM · Sky130 verification",
                                      description="Run the registered Aster Cocotb suite on the committed revision.",
                                      actor=actor, now=now, initial_plan=body, initial_message="Aster visible suite")
        else:
            task = existing.task
            plan, _ = tasks.append_plan(scope=scope, design_id=DESIGN, task_id=task.task_id,
                                        body=body, message="Aster visible suite", actor=actor, now=now)
        assert plan is not None
        profile_store = SimulatorProfileStore(db)
        profile_name = "aster-verilator"
        spec = SimulatorProfileSpec(catalogue_profile_id="verilator", hdl_standard="systemverilog-2017",
                                    stages=("simulation",), resources=body.resources)
        profile = next((entry for entry in profile_store.list(scope=scope, limit=100)
                        if entry.name == profile_name), None)
        if profile is None:
            _, simulator, _ = SimulatorProfileService(profile_store).create(
                scope=scope, name=profile_name, display_name="Aster Verilator",
                description="Managed Aster Cocotb simulation", spec=spec, actor=actor, now=now,
            )
        else:
            simulator = profile_store.get_version(scope=scope, profile_id=profile.profile_id,
                                                  version=profile.default_version)
            if simulator is None or simulator.spec != spec:
                raise ValueError("Existing Aster simulator profile has different settings")
        graph = WorkflowGraph.model_validate({"nodes": [{"id": "simulation", "kind": "simulation"}]})
        workflows = VerificationWorkflowService(plans)
        draft = plans.get_draft(scope=scope, design_id=DESIGN, task_id=task.task_id)
        if draft is None:
            draft, _ = workflows.save_draft(
                scope=scope, design_id=DESIGN, task_id=task.task_id, graph=graph,
                expected_version=0, expected_checksum="", actor=actor, now=now,
            )
        published, _, _ = workflows.publish(
            scope=scope, design_id=DESIGN, task_id=task.task_id, graph=graph,
            expected_version=draft.version, expected_checksum=draft.checksum, actor=actor, now=now,
        )
        makefile, suite = managed_visible_suite("aster_rv32im", root=ROOT)
        assets = []
        for name, role in ((suite.path, "testbench"), (makefile, "support")):
            content = (ROOT / name).read_bytes()
            assets.append(PlanAsset(path=name, role=role, checksum=sha256_of(content), size_bytes=len(content)))
        plans.pin_plan(
            scope=scope, design_id=DESIGN, task_id=task.task_id, plan_version_id=plan.plan_version_id,
            pin=PlanInputPin(revision_id=REVISION, resources=body.resources, accept_clamp=True,
                             workflow_version_id=published.workflow_version_id,
                             simulator_profile_version_id=simulator.profile_version_id,
                             providers=(StageProvider(stage="simulation"),),
                             assets=PlanAssets(files=tuple(assets), expected_tests=suite.expected_tests,
                                               entry_file=suite.path)),
            actor=actor, now=now,
        )
        submitted = ManagedRunSubmission(
            RunService(ledger, runs), QuotaStore(db), image_id=instance["images"]["managed"],
            verification_tasks=tasks, plan_pins=plans,
            published=PublishedPlanService(workflows=plans, profiles=profile_store, pins=RunInputPinStore(db)),
        ).submit(
            scope=scope, actor=actor, design_id=DESIGN, design_revision_id=REVISION,
            profile="managed-simulation", version=1, idempotency_key="aster-sky130-paired-verification-v1",
            accept_clamp=True, verification_task_id=task.task_id, verification_plan_version_id=plan.plan_version_id,
        )
        print(f"Verification {submitted.run.run_id} {submitted.run.state}", flush=True)
        return 0
    if args.status:
        from app.errors import ChipDesignError
        from app.verification.orfs_experiment_service import OrfsExperimentService

        service = OrfsExperimentService(
            experiments, OrfsRunManager(store=store, artifacts=artifacts,
                runner_factory=_default_runner_factory(artifacts), autostart=False),
            artifacts, runs, RunManifestStore(db, objects=UnifiedArtifactBytes(artifacts)),
        )
        with db.connection() as conn:
            records = db.fetch_all(conn, "SELECT run_id,state FROM platform_unified_runs "
                                   "WHERE design_revision_id=%s ORDER BY created_at", (REVISION,))
        for item in records:
            if item["state"] == "PASSED":
                try:
                    checksum = service._verified_revision(scope, item["run_id"], DESIGN, REVISION)
                    print(f"  Verified manifest {checksum}")
                    run = runs.get(scope=scope, run_id=item["run_id"])
                    assert run is not None and run.manifest is not None
                    document = service.manifests.read_document(scope=scope, run_id=run.run_id,
                                                               version=run.manifest.version)
                    for entry in document.published():
                        sim = entry.publication.simulation if entry.publication else None
                        if sim:
                            print(f"  results.xml tests={sim.counts.tests} failures={sim.counts.failures} "
                                  f"skipped={sim.counts.skipped} {sim.result.checksum}")
                except ChipDesignError as exc:
                    print(f"  Gate {item['run_id']}: {exc}")
            print(f"Verification {item['run_id']} {item['state']}")
        for row in recent:
            if row.revision_id == REVISION:
                print(f"ORFS {row.run_id} {row.status} {row.reason}")
                if row.report and row.params.get("experiment_id") is None:
                    request_ref = row.report.artifacts.get("request")
                    if request_ref:
                        request = json.loads(artifacts.authoritative_view().read_bytes(request_ref))
                        print(f"  image={request.get('sandbox_image')} resources={request.get('sandbox_resources')}")
        for item in experiments.recent_for_design(scope, DESIGN):
            plan, decision = experiments.get(scope, item["experiment_id"])
            print(f"Experiment {plan.experiment_id} {decision.outcome if decision else 'active'}")
            if decision:
                print(decision.reason)
                if decision.median_area_improvement is not None:
                    print(f"  median_area_improvement={decision.median_area_improvement:.3%}")
                trial_index = {item.run_id: item for item in plan.trials()}
                for observation in decision.evidence:
                    trial = trial_index.get(observation.run_id)
                    if trial is None:
                        continue
                    ppa = observation.ppa
                    print(
                        f"  pair={trial.pair} {trial.arm} util={trial.core_utilization}% "
                        f"area={ppa.core_area_um2}um2 instance={ppa.instance_area_um2}um2 "
                        f"setup={ppa.setup_ws_ns}ns hold={ppa.hold_ws_ns}ns "
                        f"power={ppa.power_total_w}W drc={observation.route_drc_violations} "
                        f"elapsed={observation.elapsed_seconds}s"
                    )
            for trial in plan.trials():
                record = store.get(scope=scope, run_id=trial.run_id)
                print(f"  {trial.pair} {trial.arm} {trial.core_utilization} {trial.run_id} "
                      f"{record.status if record else 'not dispatched'}")
        return 0
    if args.experiment:
        from app.agent.llm_factory import build_llm
        from app.runtime.env import load_env_file
        from app.tools.eda.orfs_experiments import ExperimentRequest
        from app.verification.orfs_experiment_service import OrfsExperimentService

        service = OrfsExperimentService(
            experiments, OrfsRunManager(store=store, artifacts=artifacts,
                runner_factory=_default_runner_factory(artifacts), autostart=False),
            artifacts, runs, RunManifestStore(db, objects=UnifiedArtifactBytes(artifacts)),
        )
        baseline, verification = args.experiment
        service._verified_revision(scope, verification, DESIGN, REVISION)
        environment = dict(os.environ)
        load_env_file(ROOT / ".env", env=environment)
        plan = service.start(scope, DESIGN, actor, ExperimentRequest(
            baseline_run_id=baseline, verification_run_id=verification, objective="area",
        ), None if args.deterministic else build_llm(environment))
        print(f"Experiment {plan.experiment_id} queued", flush=True)
        return 0
    if any(run.status in ("pending", "running") for run in recent) or any(
            run.revision_id == REVISION and run.status == "succeeded" and not args.fresh_baseline for run in recent):
        raise ValueError("An active run or an existing result was found")
    manager = OrfsRunManager(store=store, artifacts=artifacts, runner_factory=_default_runner_factory(artifacts),
                             autostart=False, max_inflight=1)
    run_id = uuid4().hex
    manager.submit(scope=scope, run_id=run_id, design_id=DESIGN, revision_id=REVISION,
        rtl_path=file.path, requested_by=actor, rtl_source=file.text.encode("utf-8"),
        top="aster_rv32im", platform="sky130hd", clock_port="clk", clock_period_ns=100,
        core_utilization=30, timeout_s=1800)
    print(f"Started ORFS {run_id}", flush=True)
    manager.drain()
    result = store.get(scope=scope, run_id=run_id)
    print(f"ORFS {run_id}: {result.status if result else 'missing'}; {result.reason if result else ''}", flush=True)
    return 0 if result and result.status == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
