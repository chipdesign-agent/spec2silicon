"""真实 test MySQL/MinIO 的优化账本与事务恢复，不伪造 EDA 执行。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.errors import ArtifactIntegrityError, ConflictError, QuotaExceededError
from app.models.enums import ArtifactKind
from app.persistence.orfs_run_store import OrfsRunRecord
from app.persistence.physical_optimization_schema import LAYOUTS
from app.security.scope import ResourceScope
from app.tools.eda.orfs import OrfsReport
from app.verification.physical_optimization_models import (
    Approval,
    Candidate,
    Plan,
    Proposal,
    Session,
    SessionRequest,
    Trial,
)
from app.verification.physical_optimization_service import PhysicalOptimizationService
from app.verification.physical_optimization_store import PhysicalOptimizationStore, trial_id
from tests.support.unified_mysql import isolated_unified_storage

pytestmark = pytest.mark.storage_docker


@pytest.fixture(scope="module")
def storage(tmp_path_factory):
    # 只使用本用例创建的两个临时存储容器，不回收其他会话的历史容器。
    import tests.support.unified_mysql as support

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(support, "_reap_stale_scratch", lambda: None)
        with isolated_unified_storage(tmp_path_factory.mktemp("physical-optimization")) as opened:
            yield SimpleNamespace(platform=opened.database, store=opened.artifacts)


def create(storage):
    scope = ResourceScope.workspace_scope("local", "default", "test", "user:fixture")
    now = datetime.now(UTC)
    session = Session(
        session_id=uuid4().hex,
        scope_key=scope.scope_key,
        design_id=uuid4().hex,
        actor="user:fixture",
        request=SessionRequest(baseline_run_id=uuid4().hex),
        model={},
        created_at=now,
        updated_at=now,
    )
    store = PhysicalOptimizationStore(storage.platform)
    return scope, store, store.create(scope, session, session.session_id)


def ready(storage):
    scope, store, session = create(storage)
    ref = storage.store.put_json(run_id=session.session_id, name="test_evidence", payload={"test_only": True})
    candidate = Candidate(
        candidate_id="util",
        kind="utilization",
        rationale="Test fixture",
        risk="Unverified",
        validation="Native report",
        evidence_ids=(session.request.baseline_run_id,),
        core_utilization=45,
    )
    plan = Plan(
        version=1,
        evidence_ref=ref,
        evidence_checksum=ref.checksum,
        targets=session.request.targets,
        budget=session.request.budget,
        proposal=Proposal(summary="Unexecuted test plan", candidates=(candidate,)),
        created_at=datetime.now(UTC),
    )
    owned = store.claim(scope, session.session_id)
    assert owned is not None
    store.put_plan(scope, session.session_id, plan, fence=owned.fence)
    return scope, store, store.get(scope, session.session_id), plan


def test_migration_is_reentrant_and_layouts_verified(storage):
    assert storage.platform.apply_unified_schema(allow_test=True) == ()
    with storage.platform.connection() as conn:
        assert all(layout.verify(conn) for layout in LAYOUTS)


def test_backup_inventory_includes_all_optimization_tables(storage):
    from app.persistence.artifact_index import DEFAULT_TABLE
    from app.persistence.schema import applied_migrations
    from app.persistence.unified_backup import _table_set

    with storage.platform.connection() as conn:
        selected = _table_set(DEFAULT_TABLE, applied_migrations(conn))
    assert {layout.name for layout in LAYOUTS} <= selected


def test_evidence_roundtrip_uses_minio_and_checksum(storage):
    scope, store, session, plan = ready(storage)
    assert storage.store.authoritative_view().read_bytes(plan.evidence_ref)
    assert store.plan(scope, session.session_id, 1).checksum == plan.checksum
    assert store.messages(scope, session.session_id)[-1]["role"] == "assistant"


def test_double_approval_replays_without_resetting_budget(storage):
    scope, store, session, plan = ready(storage)
    approval = Approval(expected_version=1, checksum=plan.checksum, candidate_ids=("util",))

    def approve():
        return store.approve(scope, session.session_id, approval, session.actor)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: approve(), range(2)))
    assert results[0].event_seq == results[1].event_seq
    assert store.get(scope, session.session_id).total_runs == 0


def test_edit_invalidates_approval_and_stale_approval_is_rejected(storage):
    scope, store, session, plan = ready(storage)
    updated = plan.model_copy(update={"version": 2})
    store.put_plan(scope, session.session_id, updated)
    with pytest.raises(ConflictError):
        store.approve(
            scope,
            session.session_id,
            Approval(expected_version=1, checksum=plan.checksum, candidate_ids=("util",)),
            session.actor,
        )


def test_fence_prevents_late_worker_writes(storage):
    scope, store, session = create(storage)
    owned = store.claim(scope, session.session_id)
    assert store.claim(scope, session.session_id) is None
    store.cancel(scope, session.session_id)
    with pytest.raises(ConflictError):
        store.checkpoint(scope, session.session_id, owned.fence, {"status": "WAITING_APPROVAL"}, "plan_ready")


def test_budget_is_charged_before_call_and_survives_restart(storage):
    scope, store, session = create(storage)
    owned = store.claim(scope, session.session_id)
    for _ in range(4):
        store.reserve_call(scope, session.session_id, owned.fence)
    with pytest.raises(QuotaExceededError):
        store.reserve_call(scope, session.session_id, owned.fence)
    assert PhysicalOptimizationStore(storage.platform).get(scope, session.session_id).model_calls == 4


def test_stable_trial_reservation_does_not_charge_twice(storage):
    scope, store, session, plan = ready(storage)
    approval = Approval(expected_version=1, checksum=plan.checksum, candidate_ids=("util",))
    store.approve(scope, session.session_id, approval, session.actor)
    owned = store.claim(scope, session.session_id)
    trial = Trial(
        trial_id=trial_id(session.session_id, 1, "util"),
        session_id=session.session_id,
        plan_version=1,
        candidate=plan.proposal.candidates[0],
        orfs_run_id=uuid4().hex,
    )
    store.put_trial(scope, session.session_id, owned.fence, trial, reserve_run=True)
    store.put_trial(scope, session.session_id, owned.fence, trial, reserve_run=True)
    assert store.get(scope, session.session_id).total_runs == 1
    assert len(store.trials(scope, session.session_id)) == 1


def test_cancel_keeps_active_tool_pending_until_observed_completion(storage):
    scope, store, session, plan = ready(storage)
    store.approve(
        scope,
        session.session_id,
        Approval(expected_version=1, checksum=plan.checksum, candidate_ids=("util",)),
        session.actor,
    )
    assert store.cancel(scope, session.session_id).status == "STOP_AFTER_CURRENT"
    assert store.get(scope, session.session_id).cancel_requested


def test_service_audits_to_approval_without_dispatching_and_replays_approval(storage):
    # 报告与模型为显式夹具，只有 MySQL/MinIO 事务是实际执行；没有仿真 PASS 声明。
    scope, store, session = create(storage)
    rid, revision = session.request.baseline_run_id, uuid4().hex
    ref = storage.store.put_bytes(
        run_id=rid, name="rtl", data=b"module fifo(input clk); endmodule", kind=ArtifactKind.RTL
    )
    params = {
        "rtl_ref": ref.model_dump(mode="json"),
        "rtl_path": "rtl/fifo.sv",
        "top": "fifo",
        "platform": "sky130hd",
        "clock_port": "clk",
        "clock_period_ns": 10.0,
        "core_utilization": 40,
        "timeout_s": 900.0,
    }
    native = params | {"sandbox_image": "sha256:" + "a" * 64, "sandbox_resources": {"cpus": 2, "memory": "3072m"}}
    report = OrfsReport(
        status="OK",
        run_id=rid,
        platform="sky130hd",
        design="fifo",
        isolation="docker",
        artifacts={
            "request": storage.store.put_json(run_id=rid, name="request", payload=native),
            "constraint.sdc": storage.store.put_bytes(
                run_id=rid, name="sdc", data=b"create_clock -period 10 [get_ports clk]", kind=ArtifactKind.TIMING
            ),
            "6_report.json": storage.store.put_json(run_id=rid, name="ppa", payload={}),
            "6_final.gds": storage.store.put_bytes(run_id=rid, name="gds", data=b"test-only", kind=ArtifactKind.GDS),
        },
    )
    now = datetime.now(UTC)
    record = OrfsRunRecord(
        run_id=rid,
        scope_key=scope.scope_key,
        tenant_id=scope.tenant,
        design_id=session.design_id,
        revision_id=revision,
        top_module="fifo",
        platform="sky130hd",
        status="succeeded",
        requested_by=session.actor,
        params=params,
        runner_run_id=rid,
        report=report,
        reason="",
        created_at=now,
        started_at=now,
        finished_at=now,
    )
    manager = Mock()
    manager.get_run.return_value = record
    candidate = Candidate(
        candidate_id="util",
        kind="utilization",
        rationale="Test-only",
        risk="Unverified",
        validation="Read report",
        evidence_ids=(rid,),
        core_utilization=45,
    )
    model = Mock()
    model.generate.return_value = Proposal(summary="Test-only plan", candidates=(candidate,)).model_dump_json()
    service = PhysicalOptimizationService(
        store=store,
        manager=manager,
        artifacts=storage.store,
        runs=Mock(),
        manifests=Mock(),
        model_for=lambda *_: model,
        authorize=lambda *args, **kwargs: None,
    )
    service.revision_context = lambda *_: {"revisions": []}
    service.advance(scope, session.session_id)
    ready_session = store.get(scope, session.session_id)
    assert ready_session.status == "WAITING_APPROVAL"
    assert ready_session.model_calls == 2
    manager.submit.assert_not_called()
    service.preflight = lambda *_: None
    plan = store.plan(scope, session.session_id, 1)
    approval = Approval(expected_version=1, checksum=plan.checksum, candidate_ids=("util",))
    first = service.approve(scope, session.session_id, approval, session.actor)
    replay = service.approve(scope, session.session_id, approval, session.actor)
    assert first.event_seq == replay.event_seq
    manager.submit.assert_not_called()


def test_corrupt_checkpoint_is_rejected(storage):
    scope, store, session = create(storage)
    with storage.platform.transaction() as conn:
        storage.platform.execute(
            conn,
            "UPDATE platform_physical_optimization_sessions SET checksum=%s WHERE session_id=%s",
            ("sha256:" + "f" * 64, session.session_id),
        )
    with pytest.raises(ArtifactIntegrityError):
        store.get(scope, session.session_id)
