"""Resource diagnostics are never a substitute for simulator evidence."""
from datetime import datetime
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.errors import CommandNotAllowedError
from app.runtime.isolation import IsolationMode, SandboxPlan
from app.runtime.process import ProcessExecutor
from app.runtime.resource_guardian import Reading, ResourceGuardian, RiskWindow, capacity_block, read_counters
from app.runtime.whitelist import CommandRegistry
from app.scheduling.task_resources import TaskResourceService
from app.security.scope import ResourceScope

CID = "a" * 64


def test_fixed_container_probe_and_counters():
    cmd = CommandRegistry()
    argv = cmd.build("docker.memory", positionals=(CID,))
    assert argv[:4] == ["docker", "exec", CID, "/bin/cat"]
    assert all(path.startswith("/sys/fs/cgroup/") for path in argv[4:])
    for args in ((), (CID[:12],), (CID, "ls")):
        with pytest.raises(CommandNotAllowedError):
            cmd.build("docker.memory", positionals=args)
    with pytest.raises(CommandNotAllowedError):
        cmd.build("docker.resource_events", flags=("--filter=container=" + CID,))
    reading = read_counters("10485760\n67108864\nmax 3\noom_kill 1\nfull avg10=1.25 avg60=0\n"
                            "usage_usec 10000\n2097152\n12582912\n")
    assert reading == Reading(10, 64, swap=2, peak=12, pressure=1.25, hits=3, kills=1, cpu_us=10000)


def test_rolling_risk_is_not_a_verdict():
    window = RiskWindow()
    for n in range(4):
        value = window.observe(n * 4, Reading(600 + n * 100, 1000, cpu_us=n * 4000000))
        if n < 3:
            assert value["seconds_to_limit"] is None
    assert value["seconds_to_limit"] == 4 and value["risk"] == "high"
    assert value["cpu_percent"] == 100.0
    assert window.observe(14, Reading(990, 1000, pressure=4, cpu_us=14000000))["risk"] == "critical"
    assert window.observe(16, Reading(300, 1000))["risk"] == "normal"
    assert window.observe(35, Reading(400, 1000))["seconds_to_limit"] is None


def test_preflight_includes_reserve_but_not_swap(monkeypatch):
    monkeypatch.setattr(Path, "read_text", lambda *a, **kw: "MemAvailable: 1048576 kB\nSwapFree: 9000000 kB")
    assert capacity_block(512) is None
    reason = capacity_block(513)
    assert reason.event()["available_mib"] == 1024
    assert reason.event()["cause"] == "host_memory_low"
    monkeypatch.setattr(Path, "read_text", lambda *a, **kw: "unknown")
    assert capacity_block(8192) is None


@pytest.mark.parametrize(("event", "timeout", "expected"), [
    (CID + " oom", False, "oom"), (CID + " kill", False, "interrupted"),
    ("b" * 64 + " oom", False, None), ("exit 137", False, None),
    (CID + " kill", True, "timeout"), ("", False, None),
])
def test_terminal_event_needs_exact_identity(event, timeout, expected):
    executor = Mock()
    executor.run.return_value.stdout = event
    messages = []
    guardian = ResourceGuardian(executor, CID, messages.append, 60)
    assert guardian.finish(failed=True, timed_out=timeout) == expected
    assert messages[-1]["cause"] == expected and messages[-1]["finished"]
    if timeout:
        executor.run.assert_not_called()


def test_telemetry_unavailable_does_not_mask_oom():
    guardian = ResourceGuardian(Mock(), CID, Mock(side_effect=OSError()), 60)
    assert guardian.finish(failed=True, timed_out=False, inspected_oom=True) == "oom"


def test_cid_receipt_preserves_sandbox_and_cleanup(tmp_path):
    plan = SandboxPlan(IsolationMode.DOCKER, IsolationMode.DOCKER, image="local:test", mount_root=tmp_path)
    executor = ProcessExecutor(argv_wrapper=plan.wrap)
    observer = executor.with_container_receipt(tmp_path / "cid")
    argv = observer._argv_wrapper(["make"], tmp_path, 10)
    assert argv[:3] == ["docker", "run", f"--cidfile={tmp_path / 'cid'}"]
    assert argv[:2] + argv[3:] == plan.wrap(["make"], tmp_path, 10)


def test_terminal_sample_suppresses_stale_metrics():
    from unittest.mock import MagicMock

    def row(execution, **kw):
        return {"sampled_at": datetime(2026, 1, 1), "run_id": "logical",
                "payload_json": json.dumps(dict(execution_id=execution, stage="route", **kw))}
    db = MagicMock()
    db.fetch_all.side_effect = [[], [
        row("a", finished=True, cause="oom"), row("a", risk="critical"),
        row("b", finished=True), row("b", risk="high"), row("c", risk="warning"),
        row("d", risk="invalid"),
    ]]
    status = TaskResourceService(db).status(ResourceScope.workspace_scope("local", "default", "dev", "user:test"))
    assert [(s.execution_id, s.run_id) for s in status.runtime_samples] == [("c", "logical")]
    assert [(s.execution_id, s.cause) for s in status.recent_issues] == [("a", "oom")]
