from datetime import datetime
from unittest.mock import MagicMock

from app.scheduling.task_resources import TaskResourceService
from app.security.scope import ResourceScope


def test_resource_status_uses_workspace_leases_and_actual_samples():
    db = MagicMock()
    db.fetch_all.side_effect = [
        [{"host_id": "worker", "concurrent": 2, "cpus": 3, "memory_mib": 1024,
          "capacity_cpus": 8, "capacity_memory_mib": 8192, "reserved_cpus": 1, "reserved_memory_mib": 1024}],
        [{"execution_id": "e" * 32, "stage": "simulation", "sampled_at": datetime(2026, 12, 15),
          "cpu_percent": 25, "memory_used_mib": None, "memory_limit_mib": 512}],
    ]
    scope = ResourceScope.workspace_scope("local", "default", "dev", "user:local-admin")
    db.fetch_one.return_value = {"total": 2}
    status = TaskResourceService(db).status(scope)
    assert status.live_worker_sessions == 2
    assert db.fetch_one.call_args.args[-1] == (scope.scope_key,)
    assert status.workspace_allocated.cpus == 3
    assert status.hosts[0].capacity_cpus == 7
    assert status.runtime_metrics_available
    assert status.runtime_samples[0].memory_used_mib is None
    assert all(call.args[-1] == (scope.scope_key,) for call in db.fetch_all.call_args_list)


def test_no_samples_does_not_invent_runtime_usage():
    db = MagicMock()
    db.fetch_all.side_effect = [[], []]
    db.fetch_one.return_value = {"total": 0}
    status = TaskResourceService(db).status(ResourceScope.workspace_scope("local", "default", "dev", "user:local-admin"))
    assert status.workspace_allocated.concurrent == 0
    assert not status.runtime_metrics_available
    assert status.runtime_samples == []
