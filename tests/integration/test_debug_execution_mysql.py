"""P5c 真存储、恢复与本地真实 EDA 闭环。

事务测试使用构造的失败清单，不产生仿真结论。四样本闭环使用本次真实
CocotbRunner XML，模型响应为手工测试录制（replay，非 live）。
调度/Attempt/Manifest/审批走生产服务；Runtime 发布边界由测试脚手架接入，
不声称受管容器端到端，container_execution_id 只是测试关联 ID，isolation=none。
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.agent.debug_policy import strip_bug_hints
from app.agent.recording import Recording, call_fingerprint, sha256_text
from app.agent.unified_debug import debug_prompt
from app.design.binding import BindingStore, RunBindingService
from app.errors import AccessDeniedError, ArtifactIntegrityError, ConflictError, ResourceNotFoundError
from app.events.store import EventStore
from app.models.enums import ArtifactKind, Verdict
from app.models.rtl_bundle import BundleFile, RTLBundle
from app.runtime.env import with_eda_on_path
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor
from app.scheduling.leases import ResourceLeaseStore, SchedulerLeaseStore, WorkerLeaseStore
from app.scheduling.models import JobOutcome
from app.scheduling.queue import JobQueue
from app.scheduling.stage_scheduler import StageScheduler
from app.scheduling.unified_attempts import UnifiedAttemptStore
from app.scheduling.unified_sessions import WorkerSessionStore
from app.security.scope import ResourceScope
from app.storage.artifact_store import sha256_of
from app.storage.unified_artifacts import AttemptNamespace
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.job_simulation import WAVEFORM_FILENAME, WAVEFORM_NAME
from app.tools.eda.results_xml import parse_results_xml
from app.verification.debug_models import DebugCheckpoint, DebugExecution, DebugModelPin, DebugOutput
from app.verification.debug_service import DebugService, resolve_debug_model
from app.verification.debug_store import DebugExecutionStore
from app.verification.debug_worker import DebugWorker
from app.verification.patch_models import ProposalState
from app.verification.plan_models import AgentRepairPolicy, AssetRole, PlanAsset, PlanAssets
from app.workflow.unified.evidence import PublishedOutput, SimulationEvidence, StagePublication
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.models import RunState
from tests.integration.test_patch_lineage_mysql import ACTOR, Harness
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_storage

pytestmark = pytest.mark.storage_docker
ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/fifo"
SHA = "sha256:" + "a" * 64
POLICY = AgentRepairPolicy(enabled=True, max_generations=2, max_iterations=2, llm_calls_budget=2)


@pytest.fixture(scope="module")
def storage(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    with isolated_unified_storage(tmp_path_factory.mktemp("p5c-storage"), ready_ledger=True) as opened:
        yield opened


def ledger_execution(storage, model_pin=None):
    fx = Harness(storage, agent=POLICY)
    run = fx.failed_run("ledger")
    pin = fx.runs.input_pin(scope=fx.scope, run_id=run.run_id)
    now = datetime.now(UTC)
    execution = DebugExecution(
        run_id=run.run_id, stage_id="simulation", base_pin_sha256=pin.checksum,
        manifest_version=run.manifest.version, call_limit=2,
        model=model_pin or DebugModelPin(mode="replay", model="test-only", config_digest=SHA, max_calls=2),
        created_by=ACTOR, created_at=now, updated_at=now,
    )
    store = DebugExecutionStore(storage.database)
    assert store.create(scope=fx.scope, execution=execution) == execution
    return fx, store, execution


def test_budget_is_durable_and_new_actor_cannot_reset(storage):
    fx, store, execution = ledger_execution(storage)
    args = {"scope": fx.scope, "run_id": execution.run_id}
    owned = store.claim(**args)
    prompt = storage.artifacts.put_text(run_id=execution.run_id, name="prompt", text="测试",
                                        filename="prompt.txt", kind=ArtifactKind.REPORT)
    first = store.reserve(**args, fence=owned.fence, lease_seconds=300, prompt=prompt)
    assert first.calls == 1 and first.checkpoint.pending_prompt == prompt
    store.release(**args, fence=owned.fence)
    restarted = DebugExecutionStore(storage.database)
    duplicate = restarted.create(scope=fx.scope, execution=execution.model_copy(update={"created_by": "user:other"}))
    assert duplicate.calls == 1 and duplicate.created_by == ACTOR
    with pytest.raises(ConflictError):
        restarted.create(scope=fx.scope, execution=execution.model_copy(update={"stage_id": "lint"}))
    second = restarted.claim(**args)
    assert second.fence > first.fence
    with pytest.raises(ConflictError):
        store.reserve(**args, fence=first.fence, lease_seconds=300)
    assert restarted.reserve(**args, fence=second.fence, lease_seconds=300).calls == 2
    exhausted = restarted.reserve(**args, fence=second.fence, lease_seconds=300)
    assert exhausted.status == "EXHAUSTED" and exhausted.calls == 2
    assert restarted.claim(**args) == exhausted
    other = ResourceScope.workspace_scope("it-patch", "chip", "other", ACTOR)
    assert store.get(scope=other, run_id=execution.run_id) is None
    with pytest.raises(ResourceNotFoundError):
        store.cancel(scope=other, run_id=execution.run_id)


def test_claim_race_cancel_and_late_proposal_are_fenced(storage):
    fx, store, execution = ledger_execution(storage)
    args = {"scope": fx.scope, "run_id": execution.run_id}
    barrier = threading.Barrier(2)

    def claim():
        barrier.wait(timeout=10)
        try:
            return store.claim(**args)
        except ConflictError as exc:
            return exc.context["reason"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: claim(), range(2)))
    assert results.count("DEBUG_BUSY") == 1
    winner = next(item for item in results if isinstance(item, DebugExecution))
    current = store.reserve(**args, fence=winner.fence, lease_seconds=300)
    store.checkpoint(**args, fence=winner.fence, checkpoint=current.checkpoint.model_copy(update={"phase": "register"}))
    canceled = store.cancel(**args)
    assert canceled.status == "CANCELED" and canceled.calls == 1
    with pytest.raises(ConflictError):
        fx.register(execution.run_id, llm_calls=1, debug_fence=winner.fence)
    assert not fx.store.list_for_run(**args)
    store.release(**args, fence=winner.fence)
    assert store.get(**args) == canceled


def test_proposal_and_checkpoint_commit_atomically(storage, monkeypatch):
    fx, store, execution = ledger_execution(storage)
    args = {"scope": fx.scope, "run_id": execution.run_id}
    owned = store.claim(**args)
    store.reserve(**args, fence=owned.fence, lease_seconds=300)
    store.checkpoint(**args, fence=owned.fence, checkpoint=DebugCheckpoint(phase="register"))
    execute = storage.database.execute

    def fault(conn, sql, params=()):
        if "INSERT INTO platform_rtl_patch_proposals" in sql:
            raise RuntimeError("测试注入：提案写入失败")
        return execute(conn, sql, params)

    with monkeypatch.context() as patch:
        patch.setattr(storage.database, "execute", fault)
        with pytest.raises(RuntimeError, match="测试注入"):
            fx.register(execution.run_id, llm_calls=1, debug_fence=owned.fence)
    assert store.get(**args).status == "RUNNING" and not fx.store.list_for_run(**args)
    proposal, created = fx.register(execution.run_id, llm_calls=1, debug_fence=owned.fence)
    assert created and store.get(**args).proposal_id == proposal.proposal_id
    assert fx.store.insert(proposal, debug_fence=owned.fence) == (proposal, False)
    with pytest.raises(ConflictError):
        fx.store.insert(proposal, debug_fence=owned.fence - 1)


def test_corrupt_checkpoint_is_not_resumed(storage):
    fx, store, execution = ledger_execution(storage)
    with storage.database.transaction() as conn:
        storage.database.execute(conn, "UPDATE platform_debug_executions SET state_checksum=%s WHERE run_id=%s",
                                 ("sha256:" + "b" * 64, execution.run_id))
    with pytest.raises(ArtifactIntegrityError):
        store.claim(scope=fx.scope, run_id=execution.run_id)


def test_expired_lease_recovery_uses_a_new_fence(storage):
    fx, store, execution = ledger_execution(storage)
    args = {"scope": fx.scope, "run_id": execution.run_id}
    first = store.claim(**args, lease_seconds=1)
    time.sleep(1.1)
    with pytest.raises(ConflictError):
        store.reserve(**args, fence=first.fence, lease_seconds=300)
    next_owner = store.claim(**args)
    assert next_owner.fence == first.fence + 1 and next_owner.calls == 0
    store.cancel(**args)


def test_missing_native_xml_cannot_start_or_resolve_model(storage, tmp_path):
    fx = Harness(storage, agent=POLICY)
    run = fx.failed_run("no-native-xml")
    service, model = debug_service(fx, tmp_path)
    resolve = Mock(return_value=model)
    service._models = resolve
    with pytest.raises(ConflictError) as caught:
        service.start(scope=fx.scope, run_id=run.run_id, stage_id="simulation", actor=ACTOR)
    assert caught.value.context["reason"] == "EVIDENCE_MISSING"
    resolve.assert_not_called()
    assert model.selection.client.reused == 0
    assert service.store.get(scope=fx.scope, run_id=run.run_id) is None
    assert not fx.store.list_for_run(scope=fx.scope, run_id=run.run_id)


def contract_service(storage, tmp_path, monkeypatch):
    """服务故障契约专用：构造上下文，不把此路径当成原生取证验收。"""
    fx, store, execution = ledger_execution(storage)
    service, model = debug_service(fx, tmp_path)
    model = replace(model, pin=execution.model)
    service._models = lambda *_: model
    from tests.unit.test_unified_debug import context
    monkeypatch.setattr(service, "_context", lambda *_: context())
    return fx, service, model, execution


@pytest.mark.parametrize("revoked_phase", ["before_claim", "after_response"])
def test_background_worker_rechecks_permissions_and_persists_blocked(storage, tmp_path, monkeypatch, revoked_phase):
    fx, service, model, execution = contract_service(storage, tmp_path, monkeypatch)
    args = {"scope": fx.scope, "run_id": execution.run_id}
    generate = Mock(return_value='{"command":"not-allowed"}')
    monkeypatch.setattr(model.selection.client, "generate", generate)
    checked = []

    def authorize(scope, actor, run_id):
        checked.append((scope, actor, run_id))
        if revoked_phase == "before_claim" or generate.call_count:
            raise AccessDeniedError("测试权限已撤销")

    worker = DebugWorker(service, authorize=authorize, poll_s=0.05)
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while service.get(**args).status != "BLOCKED" and time.monotonic() < deadline:
            time.sleep(0.05)
        blocked = service.get(**args)
        assert blocked.status == "BLOCKED" and blocked.lease_until is None
        assert blocked.calls == generate.call_count == (0 if revoked_phase == "before_claim" else 1)
        assert checked and set(checked) == {(fx.scope, ACTOR, execution.run_id)}
        assert not fx.store.list_for_run(**args)
        assert args["run_id"] not in {run_id for _, run_id in service.store.pending()}
        events = EventStore(storage.database).list(**args)
        assert events[-1].kind == "debug_updated" and events[-1].payload["status"] == "BLOCKED"
    finally:
        worker.close()


def test_cancel_waiting_proposal_closes_debug_without_model_or_container(storage, tmp_path):
    fx, store, execution = ledger_execution(storage)
    args = {"scope": fx.scope, "run_id": execution.run_id}
    claimed = store.claim(**args)
    store.reserve(**args, fence=claimed.fence, lease_seconds=300)
    store.checkpoint(**args, fence=claimed.fence, checkpoint=DebugCheckpoint(phase="register"))
    proposal, _ = fx.register(execution.run_id, llm_calls=1, debug_fence=claimed.fence)
    service, model = debug_service(fx, tmp_path)
    parent = fx.runs.get(**args)
    result = service.cancel(**args)
    assert result.status == "CANCELED" and result.proposal_id == proposal.proposal_id
    assert result.calls == 1 and result.lease_until is None
    assert fx.store.get(scope=fx.scope, proposal_id=proposal.proposal_id).state is ProposalState.CANCELED
    assert fx.runs.get(**args).manifest == parent.manifest and fx.runs.get(**args).state is RunState.FAILED
    assert service.execute(**args) == result and model.selection.client.reused == 0
    with pytest.raises(ConflictError):
        fx.store.insert(proposal, debug_fence=claimed.fence)
    assert service.cancel(**args) == result


def test_unknown_call_is_not_refunded_and_budget_exhausts(storage, tmp_path, monkeypatch):
    from app.errors import LLMUnavailableError

    fx, service, model, execution = contract_service(storage, tmp_path, monkeypatch)
    args = {"scope": fx.scope, "run_id": execution.run_id}
    generate = Mock(side_effect=[RuntimeError("测试注入：未知调用"), LLMUnavailableError("测试不可用")])
    monkeypatch.setattr(model.selection.client, "generate", generate)
    with pytest.raises(RuntimeError, match="未知调用"):
        service.execute(**args)
    interrupted = service.get(**args)
    assert interrupted.calls == 1 and interrupted.checkpoint.pending_prompt is not None
    assert interrupted.lease_until is None
    service.store = DebugExecutionStore(storage.database)
    exhausted = service.execute(**args)
    assert exhausted.status == "EXHAUSTED" and exhausted.calls == generate.call_count == 2
    assert [item["outcome"] for item in service.trace(**args)["calls"]] == ["INTERRUPTED_UNKNOWN", "LLM_UNAVAILABLE"]
    assert not fx.store.list_for_run(**args)


@pytest.mark.parametrize("mode", ["invalid_output", "cancel_during_call", "model_drift"])
def test_service_failures_never_publish_a_proposal(storage, tmp_path, monkeypatch, mode):
    fx, service, model, execution = contract_service(storage, tmp_path, monkeypatch)
    args = {"scope": fx.scope, "run_id": execution.run_id}
    generate = Mock(return_value='{"command":"not-allowed","simulation_pass":true}')
    monkeypatch.setattr(model.selection.client, "generate", generate)
    if mode == "cancel_during_call":
        def cancel(**_):
            service.cancel(**args)
            return "{}"
        generate.side_effect = cancel
        with pytest.raises(ConflictError):
            service.execute(**args)
        assert service.get(**args).status == "CANCELED" and generate.call_count == 1
    elif mode == "model_drift":
        service._models = lambda *_: replace(model, pin=model.pin.model_copy(update={"model": "other"}))
        with pytest.raises(ConflictError) as caught:
            service.execute(**args)
        assert caught.value.context["reason"] == "MODEL_CONFIG_DRIFT"
        assert service.get(**args).calls == 0 and generate.call_count == 0
    else:
        final = service.execute(**args)
        assert final.status == "EXHAUSTED" and final.calls == generate.call_count == 2
        assert final.checkpoint.feedback == "STRUCTURED_OUTPUT_INVALID"
    assert not fx.store.list_for_run(**args)


# 最小替换均取模型可见的原始语句；不把 BUG 注释写进 SEARCH。
EDITS = {
    "bug_full_off_by_one.sv": [("CNT_W'(DEPTH - 1)", "CNT_W'(DEPTH)")],
    "bug_fwft_dout.sv": [
        ("    assign dout = mem[rd_ptr];", "    // dout 仅在读接受的时钟沿更新。"),
        ("            if (rd_accept) begin", "            if (rd_accept) begin\n                dout <= mem[rd_ptr];"),
        ("            count  <= '0;", "            count  <= '0;\n            dout   <= '0;"),
    ],
    "bug_write_when_full.sv": [("assign wr_accept = wr_en;", "assign wr_accept = wr_en && !full;")],
    "bug_reset_keeps_dout.sv": [("            count  <= '0;", "            count  <= '0;\n            dout   <= '0;")],
}


def assets():
    entries = (("verification/fifo_test.py", EXAMPLE / "verification/fifo_test.py", AssetRole.TESTBENCH),
               ("reference/fifo_model.py", ROOT / "app/models/reference/fifo_model.py", AssetRole.REFERENCE_MODEL))
    return PlanAssets(files=tuple(PlanAsset(path=logical, role=role, checksum=sha256_of(path.read_bytes()),
                                          size_bytes=path.stat().st_size) for logical, path, role in entries),
                      expected_tests=7)


def local_simulation(fx, run):
    """真实工具执行；只把 Runtime 发布边界替换为显式本地测试脚手架。"""
    database, store = fx.opened.database, fx.opened.artifacts
    binding = RunBindingService(designs=fx.designs, bindings=BindingStore(database))
    scheduler = StageScheduler(database, bindings=binding, objects=fx.objects)
    assert scheduler.dispatch(scope=fx.scope, run_id=run.run_id, stage_id="simulation")
    worker_id = "p5c-" + uuid4().hex
    worker = WorkerLeaseStore(database, ttl_s=600).register(
        worker_id, "p5c-local", capacity_cpus=2, capacity_memory_mib=4096)
    leaders = SchedulerLeaseStore(database, ttl_s=600)
    leader = leaders.acquire("p5c-test")
    sessions = WorkerSessionStore(database, ttl_seconds=120)
    session = sessions.open(scope=fx.scope, worker_id=worker_id, host_id="p5c-local")
    claim = JobQueue(database).claim_unified(worker=worker, scheduler=leader, session=session, sessions=sessions)
    assert claim is not None
    attempts = UnifiedAttemptStore(database, sessions=sessions)
    attempts.mark_running(session=session, run_id=run.run_id, claim=claim)
    snapshot = fx.designs.read_revision(scope=fx.scope, revision_id=run.design_revision_id)
    source = store.put_text(run_id=run.run_id, name="input_rtl", text=snapshot.texts["rtl/fifo.sv"],
                            filename="fifo.sv", kind=ArtifactKind.RTL)
    bundle = RTLBundle(top="fifo", entry_file="rtl/fifo.sv", parameters=snapshot.body.parameters,
                       files=(BundleFile(path="rtl/fifo.sv", artifact=source),))
    env = with_eda_on_path({key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ})
    runner = CocotbRunner(ProcessExecutor(base_env=env, default_cwd=ROOT), store, example_dir=EXAMPLE)
    before = assets()
    result = runner.run(run_id=run.run_id, bundle=bundle, seed=7, cocotb_seed=7, expected_tests=7,
                        timeout_s=300, waves=True,
                        verification_files=(ROOT / "app/models/reference/fifo_model.py",),
                        verification_digest=before.protected_digest)
    assert assets() == before
    configuration = json.loads(store.read_bytes(result.run_configuration))
    assert configuration["actual_build_environment"]["isolation"] == "none"
    counts = parse_results_xml(result.results_path)
    assert counts.tests == 7 and counts == result.summary.counts
    sessions.renew(session)
    namespace = AttemptNamespace(scope=fx.scope, run_id=run.run_id, job_id=claim.job.job_id,
                                 attempt_id=claim.attempt.attempt_id, fence=claim.attempt.fencing_token)

    def stage(name, filename, data, kind=ArtifactKind.REPORT):
        return fx.objects.stage(attempt=namespace, name=name, filename=filename, kind=kind, data=data)

    xml = stage("results", "results.xml", result.results_path.read_bytes(), ArtifactKind.RESULTS_XML)
    execution = stage("tool_execution", "tool_execution.json", result.execution.model_dump_json().encode())
    receipt = stage("input_receipt", "input_receipt.json", json.dumps({
        "test_harness": "p5c-local-runtime-boundary", "isolation": "none",
        "bundle_digest": bundle.digest, "protected_assets": before.payload(),
        "run_configuration": json.loads(store.read_bytes(result.run_configuration)),
    }).encode())
    wave = stage(WAVEFORM_NAME, WAVEFORM_FILENAME, result.waveform_path.read_bytes(), ArtifactKind.WAVEFORM)
    outcome = JobOutcome.PASSED if result.summary.verdict is Verdict.PASS else JobOutcome.FAILED
    publication = StagePublication(
        attempt=namespace, session_id=session.session_id, snapshot_hash=run.snapshot_hash, stage_id="simulation",
        container_execution_id=uuid4().hex, outcome=outcome, inputs={},
        outputs=(PublishedOutput(artifact_type="cocotb-results", ref=xml),) if outcome is JobOutcome.PASSED else (),
        simulation=SimulationEvidence(expected_tests=7, counts=counts, result=xml, tool_execution=execution,
                                      input_receipt=receipt, waveform=wave),
    )
    for ref in publication.artifacts():
        fx.objects.read_verified(ref)
    ResourceLeaseStore(database).confirm_stopped(claim.job.job_id, attempt=claim.attempt.attempt,
        fencing_token=claim.attempt.fencing_token, confirmed_by="test-local-process-returned")
    with database.transaction() as conn:
        current, job = attempts.require_authority_in_transaction(conn, session=session, run_id=run.run_id, claim=claim)
        attempts.finish_publication_in_transaction(conn, current, job, publication=publication)
    manifests = RunManifestStore(database, objects=fx.objects)
    assert manifests.finalize(scope=fx.scope, run_id=run.run_id)
    leaders.release("p5c-test")
    return result, publication


def debug_service(fx, directory):
    model = resolve_debug_model(
        env={"LLM_MODE": "replay", "LLM_MODEL": "test-only-p5c", "LLM_RECORD_DIR": str(directory)},
        scope=fx.scope, model_ref=None, providers=Mock(), settings=Mock())
    service = DebugService(store=DebugExecutionStore(fx.opened.database), runs=fx.runs,
        manifests=RunManifestStore(fx.opened.database, objects=fx.objects), designs=fx.designs,
        patches=fx.service, proposals=fx.store, artifacts=fx.opened.artifacts, models=lambda *_: model)
    return service, model


@pytest.mark.requires_verilator
@pytest.mark.parametrize("bug", list(EDITS))
def test_four_fifo_bugs_replay_approval_child_native_xml(storage, tmp_path, bug, monkeypatch):
    protected = assets()
    fx = Harness(storage, agent=POLICY, text=(EXAMPLE / "bugs" / bug).read_text(), assets=protected)
    parent = fx.submit("p5c-" + bug)
    failed, publication = local_simulation(fx, parent)
    assert failed.summary.counts.failures > 0
    parent = fx.runs.get(scope=fx.scope, run_id=parent.run_id)
    parent_manifest = parent.manifest
    service, model = debug_service(fx, tmp_path)
    queued = service.start(scope=fx.scope, run_id=parent.run_id, stage_id="simulation", actor=ACTOR)
    assert queued.status == "QUEUED" and queued.calls == 0 and model.selection.client.reused == 0
    context = service._context(fx.scope, queued)
    visible = {**context, "sources": {path: {**item, "text": strip_bug_hints(item["text"])}
                                     for path, item in context["sources"].items()}}
    prompt = debug_prompt(visible, feedback="")
    response = DebugOutput(rationale="手工测试录制，非实时模型推理",
                           evidence_checksums=(publication.simulation.result.checksum,),
                           edits=tuple({"path": "rtl/fifo.sv", "search": search, "replace": replace}
                                       for search, replace in EDITS[bug])).model_dump_json()
    fingerprint = call_fingerprint(prompt=prompt)
    recording = Recording(fingerprint=fingerprint, prompt_sha256=sha256_text(prompt), hint_sha256=sha256_text(""),
                          response=response, model="test-only-p5c", transport="manual-test-fixture")
    (tmp_path / f"{fingerprint}.json").write_text(recording.to_json())
    # 某个样本在响应持久化之后注入宕机：重建服务从 apply 恢复，不再回放。
    if bug == "bug_full_off_by_one.sv":
        save = service.store.checkpoint

        def crash_after_response(**kwargs):
            saved = save(**kwargs)
            if saved.checkpoint.phase == "apply":
                raise RuntimeError("测试注入：响应已持久化后宕机")
            return saved

        with monkeypatch.context() as patch:
            patch.setattr(service.store, "checkpoint", crash_after_response)
            with pytest.raises(RuntimeError, match="响应已持久化"):
                service.execute(scope=fx.scope, run_id=parent.run_id)
        assert model.selection.client.reused == 1
        service, model = debug_service(fx, tmp_path)
    final = service.execute(scope=fx.scope, run_id=parent.run_id)
    assert final.status == "PROPOSED" and final.calls == 1
    assert model.selection.client.reused == (0 if bug == "bug_full_off_by_one.sv" else 1)
    assert service.execute(scope=fx.scope, run_id=parent.run_id) == final
    trace = service.trace(scope=fx.scope, run_id=parent.run_id)
    assert trace["simulation_verdict"] is None and trace["requires_approval"]
    assert len(trace["calls"]) == 1 and trace["calls"][0]["mode"] == "replay"
    assert fx.store.attempt_belongs(scope=fx.scope, run_id=parent.run_id, stage_id="simulation",
                                   attempt_id=publication.attempt.attempt_id)
    assert not fx.store.attempt_belongs(scope=fx.scope, run_id=parent.run_id, stage_id="simulation",
                                       attempt_id=uuid4().hex)
    fx.approve(parent.run_id, final.proposal_id)
    receipt = fx.reverify(parent.run_id, final.proposal_id)
    child = fx.runs.get(scope=fx.scope, run_id=receipt.child_run_id)
    passed, child_publication = local_simulation(fx, child)
    assert passed.summary.verdict is Verdict.PASS and passed.summary.counts.failures == 0
    assert passed.summary.counts.tests == 7 and passed.summary.counts.skipped == 0
    assert child_publication.simulation.result.checksum != publication.simulation.result.checksum
    assert failed.results_path.is_file() and passed.results_path != failed.results_path
    unchanged = fx.runs.get(scope=fx.scope, run_id=parent.run_id)
    assert unchanged.state is RunState.FAILED and unchanged.manifest == parent_manifest
    assert fx.runs.get(scope=fx.scope, run_id=child.run_id).state is RunState.PASSED
    assert assets() == protected
    assert fx.runs.input_pin(scope=fx.scope, run_id=child.run_id).plan_pin.assets == protected
    assert len(fx.store.children(scope=fx.scope, parent_run_id=parent.run_id)) == 1
    (tmp_path / "evidence.json").write_text(json.dumps({
        "mode": "replay", "response_source": "manual-test-fixture", "isolation": "none",
        "runtime_boundary": "test-harness-not-managed-container", "bug": bug,
        "parent_run_id": parent.run_id, "child_run_id": child.run_id,
        "failed_xml": str(failed.results_path), "passed_xml": str(passed.results_path),
        "failed_counts": failed.summary.counts.model_dump(), "passed_counts": passed.summary.counts.model_dump(),
        "proposal": final.proposal_id, "protected_digest": protected.protected_digest,
    }, ensure_ascii=False, indent=2))
