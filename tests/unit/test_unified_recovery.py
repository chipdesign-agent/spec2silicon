"""对账只释放复核了实际容器身份和终态的租约。"""

from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from app.errors import IsolationUnavailableError
from app.sandbox.models import ContainerInspection, ContainerSpec, ContainerState, StopReport
from app.sandbox.unified_recovery import UnifiedSandboxRecovery
from app.security.scope import ResourceScope


@pytest.fixture
def fixture():
    scope = ResourceScope(level="workspace", tenant="t", project="p", workspace="w", owner="user:a")
    image = "sha256:" + "a" * 64
    spec = ContainerSpec(job_id="1" * 32, attempt=1, fencing_token=2, tenant="t", project="p",
                         workspace="w", subject="user:a", owner="user:a", image=image,
                         argv=("sleep", "10"), cpus=1, memory_mib=512)
    row = {"lease_id": "lease", "execution_id": "execution", "job_id": spec.job_id,
           "attempt": spec.attempt, "fencing_token": spec.fencing_token, "subject": spec.subject,
           "attempt_id": "c" * 32, "run_id": "d" * 32, "session_id": "e" * 32,
           "attempt_scope_key": scope.scope_key, "stage_id": "simulation", "stage_kind": "simulation",
           "remote_execution_id": None, "remote_provider": 0,
           "container_id": "b" * 64, "container_name": spec.container_name(), "image_id": image}
    observation = ContainerInspection(container_id=row["container_id"], name=row["container_name"], image_id=image,
                                      state=ContainerState.RUNNING, labels=spec.labels())
    db = Mock()
    db.connection.return_value = nullcontext(object())
    db.transaction.return_value = nullcontext(object())
    db.fetch_all.return_value = [row]
    controller = Mock()
    return scope, row, observation, db, controller


@pytest.mark.parametrize("case", ["missing_row", "missing_container", "wrong_labels", "stop_failed", "still_running"])
def test_never_release_without_matching_terminal_inspection(fixture, case: str) -> None:
    scope, row, observation, db, controller = fixture
    controller.inspect.return_value = observation
    controller.stop.return_value = StopReport(container_id=observation.container_id, stopped=True,
                                              escalated=False, waited_s=0, detail="")
    if case == "missing_row":
        row["execution_id"] = None
    elif case == "missing_container":
        controller.inspect.side_effect = IsolationUnavailableError("fixture unavailable")
    elif case == "wrong_labels":
        controller.inspect.return_value = observation.model_copy(update={
            "labels": {**observation.labels, "cda.fencing": "8"},
        })
    elif case == "stop_failed":
        controller.stop.return_value = controller.stop.return_value.model_copy(update={"stopped": False})

    result = UnifiedSandboxRecovery(db, controller).scan(scope=scope, host_id="host")
    assert result.stopped == () and result.unresolved == (row["lease_id"],)
    db.transaction.assert_not_called()
    if case in {"missing_row", "missing_container", "wrong_labels"}:
        controller.stop.assert_not_called()


@pytest.mark.parametrize("previously_finished", [False, True])
def test_stopped_container_finalizes_history_and_releases_exact_lease(fixture, previously_finished: bool) -> None:
    scope, row, observation, db, controller = fixture
    controller.inspect.side_effect = [observation, observation.model_copy(update={
        "state": ContainerState.EXITED, "exit_code": 137,
    })]
    controller.stop.return_value = StopReport(container_id=observation.container_id, stopped=True,
                                              escalated=False, waited_s=0, detail="")
    db.fetch_one.side_effect = [{"released_at": None}, {
        "finished_at": object() if previously_finished else None, "state": ContainerState.EXITED,
    }]
    db.execute.return_value = 1
    result = UnifiedSandboxRecovery(db, controller).scan(scope=scope, host_id="host", after="previous")
    assert result.stopped == (row["lease_id"],) and result.unresolved == ()
    assert db.fetch_all.call_args.args[-1] == (scope.owner, scope.scope_key, "host", "previous")
    sql = [call.args[1] for call in db.execute.call_args_list]
    assert any("UPDATE platform_executions" in text for text in sql) is not previously_finished
    assert "UPDATE platform_resource_leases" in sql[-1]
    assert db.execute.call_args.args[-1] == (row["lease_id"],)


def test_remote_pre_execution_lease_is_released_only_without_execution_markers(fixture) -> None:
    scope, row, _observation, db, controller = fixture
    row.update(execution_id=None, remote_provider=1)
    db.fetch_one.side_effect = [
        {"run_id": row["run_id"], "job_id": row["job_id"], "scope_key": scope.scope_key,
         "session_id": row["session_id"], "fencing_token": row["fencing_token"],
         "revoked_at": object(), "expires_at": object()},
        None,  # No live worker session can still submit the remote request.
        {"remote_provider": 1},  # Exact immutable plan pin selected a remote simulation provider.
        None,  # No local container execution marker.
        None,  # RemoteExecutionStore writes this marker before its HTTP side effect.
        {"released_at": None},
    ]
    db.execute.return_value = 1

    result = UnifiedSandboxRecovery(db, controller).scan(scope=scope, host_id="host")

    assert result.stopped == (row["lease_id"],) and result.unresolved == ()
    assert not controller.inspect.called
    update = db.execute.call_args
    assert "unified_pre_execution_recovery" in update.args[1]


def test_remote_execution_marker_prevents_pre_execution_lease_release(fixture) -> None:
    scope, row, _observation, db, controller = fixture
    row.update(execution_id=None, remote_provider=1, remote_execution_id="remote-execution")

    result = UnifiedSandboxRecovery(db, controller).scan(scope=scope, host_id="host")

    assert result.stopped == () and result.unresolved == (row["lease_id"],)
    db.transaction.assert_not_called()
    assert not controller.inspect.called
