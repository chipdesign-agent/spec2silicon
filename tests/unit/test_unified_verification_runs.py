"""统一 Run 与 Verification Task/Plan 的事务和幂等契约。"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from unittest.mock import MagicMock, Mock, patch

import pytest

from app.design.binding import BindingStore, RunDesignBinding
from app.errors import ArtifactIntegrityError, ConflictError
from app.models.design_snapshot import ToolchainProfile
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanInputPin
from app.verification.task_models import VerificationContext
from app.verification.task_store import VerificationTaskStore
from app.workflow.unified.input_pin import RunInputPin, pin_managed_run
from app.workflow.unified.input_pin_store import RunInputPinStore
from app.workflow.unified.models import (
    LaunchSpec,
    RunState,
    StageKind,
    StageSpec,
    Workflow,
)
from app.workflow.unified.outbox import intent_for
from app.workflow.unified.runs import LogicalRunStore, RunService, Submission, _run

ACTOR = "user:alice"
NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
RESOURCES = ResourceRequest(cpus=1, memory_mib=2048, timeout_s=300)


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


def _workflow() -> Workflow:
    return Workflow(
        workflow_id="managed-simulation",
        version=1,
        stages=(StageSpec(stage_id="sim", kind=StageKind.SIMULATION),),
    )


def _spec() -> LaunchSpec:
    return LaunchSpec(
        runtime_profile="managed-simulation",
        runtime_profile_version=1,
        approved_toolchain=ToolchainProfile(),
        requested_resources=RESOURCES,
        approved_resources=RESOURCES,
    )


def _context(**updates: object) -> VerificationContext:
    payload: dict[str, object] = {
        "task_id": "a" * 32,
        "plan_version_id": "c" * 32,
        "plan_version": 1,
        "plan_checksum": "sha256:" + "3" * 64,
    }
    payload.update(updates)
    return VerificationContext.model_validate(payload)


def _row(**updates: object) -> dict[str, object]:
    spec = _spec()
    flow = _workflow()
    row: dict[str, object] = {
        "run_id": "d" * 32,
        "scope_key": _scope().scope_key,
        "scope_json": _scope().model_dump_json(),
        "design_id": "b" * 32,
        "design_revision_id": "e" * 32,
        "snapshot_hash": "sha256:" + "1" * 64,
        "binding_checksum": "sha256:" + "2" * 64,
        "workflow_id": flow.workflow_id,
        "workflow_version": flow.version,
        "workflow_sha256": flow.checksum,
        "runtime_profile": spec.runtime_profile,
        "runtime_profile_version": spec.runtime_profile_version,
        "configuration_json": json.dumps({"overrides": spec.overrides.payload(), "top_module": None}),
        "approved_toolchain_json": spec.approved_toolchain.model_dump_json(),
        "requested_resources_json": spec.requested_resources.model_dump_json(),
        "approved_resources_json": spec.approved_resources.model_dump_json(),
        "actor": ACTOR,
        "request_sha256": "sha256:" + "4" * 64,
        "idempotency_key_sha256": "sha256:" + "5" * 64,
        "state": RunState.QUEUED.value,
        "generation": 0,
        "created_at": NOW.replace(tzinfo=None),
        "finished_at": None,
        "cancel_requested_at": None,
        "manifest_ref_json": None,
    }
    row.update(updates)
    return row


def _binding() -> RunDesignBinding:
    return RunDesignBinding(
        run_id="d" * 32,
        scope=_scope(),
        design_id="b" * 32,
        design_revision_id="e" * 32,
        snapshot_hash="sha256:" + "1" * 64,
        design_config_hash="sha256:" + "6" * 64,
        manifest_ref=Mock(),
        entry_file="rtl/fifo.sv",
        top_module="fifo",
        inputs=(),
        run_overrides=Mock(),
        config_hash="sha256:" + "7" * 64,
        binding_checksum="sha256:" + "2" * 64,
        created_by=ACTOR,
        created_at=NOW,
    )


def _plan_pin(**updates: object) -> PlanInputPin:
    payload: dict[str, object] = {
        "revision_id": "e" * 32,
        "workflow_version_id": "1" * 32,
        "simulator_profile_version_id": "2" * 32,
        "resources": {"cpus": 1, "memory_mib": 2048, "timeout_s": 300},
        "providers": [{"stage": "simulation", "backend": "local", "recipe": "default"}],
        "assets": {
            "files": [{"path": "verification/fifo_test.py", "role": "testbench",
                       "checksum": "sha256:" + "8" * 64, "size_bytes": 128}],
            "expected_tests": 7,
        },
    }
    payload.update(updates)
    return PlanInputPin.model_validate(payload)


def _pin(plan_pin: PlanInputPin | None = None) -> RunInputPin:
    return pin_managed_run(
        design_id="b" * 32, revision_id="e" * 32,
        snapshot_hash="sha256:" + "1" * 64, binding_checksum="sha256:" + "2" * 64,
        workflow=_workflow(), spec=_spec(), accept_clamp=False,
        verification=_context() if plan_pin is not None else None,
        plan_pin=plan_pin,
        reason=None if plan_pin is not None else "no_verification_context",
    )


def _store() -> LogicalRunStore:
    store = object.__new__(LogicalRunStore)
    store._db = Mock(spec=PlatformDatabase)
    store._bindings = Mock(spec=BindingStore)
    store._verification_tasks = Mock(spec=VerificationTaskStore)
    store._input_pins = Mock(spec=RunInputPinStore)
    return store


def test_historical_run_row_without_verification_columns_remains_readable() -> None:
    run = _run(_row())
    assert run.verification_task_id is None
    assert run.verification_plan_version_id is None
    assert run.verification_plan_version is None
    assert run.verification_plan_checksum is None


def test_verification_context_is_locked_before_any_run_graph_write() -> None:
    store = _store()
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    flow = _workflow()
    binding = _binding()
    context = _context()
    events: list[str] = []
    store._verification_tasks.lock_context.side_effect = lambda *args, **kwargs: events.append("lock")
    store._db.execute.side_effect = lambda _conn, sql, _params: events.append(sql)
    store._bindings.insert_in_transaction.side_effect = lambda *args: events.append("binding")
    store._input_pins.insert_in_transaction.side_effect = lambda *args, **kwargs: events.append("pin")
    store._db.fetch_one.return_value = {
        "job_id": intent_for(binding.scope, binding.run_id, "sim").job_id,
        "scope_key": binding.scope.scope_key,
    }

    store._insert_graph(conn, binding, flow, _spec(), "key", "checksum", context, _pin(_plan_pin()))

    assert events[0] == "lock"
    assert events[1].startswith("INSERT INTO platform_unified_runs")
    assert "binding" in events
    # 冻结输入必须落在同一个事务、Run 行之后：否则会出现“有 Run 没输入”。
    assert events.index("binding") < events.index("pin")
    store._verification_tasks.lock_context.assert_called_once_with(
        conn, scope=binding.scope, design_id=binding.design_id, context=context
    )
    cursor.executemany.assert_called_once()


def test_context_lock_failure_performs_no_run_graph_write() -> None:
    store = _store()
    conn = MagicMock()
    store._verification_tasks.lock_context.side_effect = ConflictError("Verification Task 已归档")

    with pytest.raises(ConflictError, match="归档"):
        store._insert_graph(conn, _binding(), _workflow(), _spec(), "key", "checksum", _context())

    store._db.execute.assert_not_called()
    store._bindings.insert_in_transaction.assert_not_called()
    store._input_pins.insert_in_transaction.assert_not_called()
    conn.cursor.assert_not_called()


def test_insert_rolls_back_transaction_when_graph_write_fails() -> None:
    store = _store()
    conn = object()
    events: list[str] = []

    @contextmanager
    def transaction():
        events.append("begin")
        try:
            yield conn
        except BaseException:
            events.append("rollback")
            raise
        else:
            events.append("commit")

    store._db.transaction.side_effect = transaction
    store._db.fetch_one.return_value = {
        "workflow_sha256": _workflow().checksum,
        "definition_json": json.dumps(
            _workflow().definition(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ),
    }
    store._replay = Mock(return_value=None)
    store._insert_graph = Mock(side_effect=RuntimeError("graph fault"))
    store.get = Mock()

    with pytest.raises(RuntimeError, match="graph fault"):
        store.insert(
            binding=_binding(), workflow=_workflow(), spec=_spec(), key="key", checksum="checksum",
            verification=_context(), pin=_pin(_plan_pin()),
        )

    assert events == ["begin", "rollback"]
    store.get.assert_not_called()


def test_idempotent_replay_returns_before_archived_task_lock() -> None:
    store = _store()
    existing = _run(_row(
        verification_task_id="a" * 32,
        verification_plan_version_id="c" * 32,
        verification_plan_version=1,
        verification_plan_checksum="sha256:" + "3" * 64,
    ))
    store._replay = Mock(return_value=Submission(existing, False))

    result = store.insert(
        binding=_binding(), workflow=_workflow(), spec=_spec(), key="key", checksum="checksum",
        verification=_context(), pin=_pin(_plan_pin()),
    )

    assert result.created is False and result.run.run_id == existing.run_id
    store._db.transaction.assert_not_called()
    store._verification_tasks.lock_context.assert_not_called()


def test_replay_with_different_request_checksum_is_conflict() -> None:
    store = _store()
    store._by_key = Mock(return_value=_row(request_sha256="sha256:" + "9" * 64))
    with pytest.raises(ConflictError, match="幂等键"):
        store._replay(_scope(), ACTOR, "key", "different")
    store._db.transaction.assert_not_called()


def test_plan_identity_mismatch_is_integrity_error_before_run_insert() -> None:
    store = _store()
    conn = MagicMock()
    store._verification_tasks.lock_context.side_effect = ArtifactIntegrityError("Plan 身份已变化")
    with pytest.raises(ArtifactIntegrityError, match="Plan 身份"):
        store._insert_graph(conn, _binding(), _workflow(), _spec(), "key", "checksum", _context())
    store._db.execute.assert_not_called()


def test_run_request_fingerprint_includes_task_and_plan_identity() -> None:
    designs = Mock()
    revision = Mock(design_id="b" * 32, snapshot_hash="sha256:" + "1" * 64, top_module="fifo")
    designs.read_revision.return_value = Mock(revision=revision)
    store = Mock(spec=LogicalRunStore)
    run = _run(_row())
    store.insert.return_value = Submission(run, True)
    service = RunService(designs, store)
    request = dict(
        scope=_scope(), actor=ACTOR, design_id="b" * 32, design_revision_id="e" * 32,
        workflow=_workflow(), spec=_spec(), idempotency_key="same-key",
    )

    with patch("app.workflow.unified.runs.build_binding", return_value=_binding()):
        service.submit(**request, verification=_context(), plan_pin=_plan_pin())
        first = store.insert.call_args.kwargs["checksum"]
        service.submit(**request, verification=_context(), plan_pin=_plan_pin())
        assert store.insert.call_args.kwargs["checksum"] == first
        service.submit(**request, verification=_context(plan_version_id="f" * 32), plan_pin=_plan_pin())
        changed_plan = store.insert.call_args.kwargs["checksum"]
        service.submit(**request, verification=_context(task_id="9" * 32), plan_pin=_plan_pin())
        changed_task = store.insert.call_args.kwargs["checksum"]

    assert len({first, changed_plan, changed_task}) == 3
