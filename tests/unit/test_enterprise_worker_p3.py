"""阶段 3 纯逻辑测试：合成 XML 只用于边界测试，不作为实机 PASS 证据。"""

from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.design.binding import DesignBindingRef
from app.errors import (
    ConfigurationError,
    ConflictError,
    DesignBindingInvalidError,
    IsolationUnavailableError,
    ResourceNotFoundError,
    SimulationResultError,
    ToolNotInstalledError,
    UnsupportedToolError,
)
from app.models.artifacts import ArtifactRef
from app.models.execution import ExecutionResult as ToolExecution
from app.models.results import SimulationSummary
from app.runtime.workspace import RunWorkspace
from app.sandbox.controller import HostSandboxController, _parse_inspection
from app.sandbox.executor import ExecutionOutcome, ManagedDockerExecutor
from app.sandbox.models import ContainerInspection, ContainerState, FailureClass, LogChunk, design_binding_labels
from app.sandbox.storage import ExecutionRecord, SimulationResultStore
from app.scheduling.commands import JobCommandPolicy
from app.scheduling.models import (
    AttemptRecord,
    ClaimResult,
    JobOutcome,
    JobRecord,
    JobState,
    LeaseRecord,
    ResourceRequest,
    WorkerRecord,
    WorkerState,
)
from app.scheduling.queue import bound_request_hash
from app.scheduling.serve import PreparedJobExecutor
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.job_verdict import EnterpriseSimulationVerdict
from app.tools.eda.results_xml import assess_results_xml

JOB = "a" * 32
SCOPE = ResourceScope.workspace_scope("local", "default", "local", "user:local")
NOW = datetime.now(UTC)
POLICY = JobCommandPolicy({"fifo_sim": {"design": "fifo"}})
REFERENCE = DesignBindingRef("b" * 32, "sha256:" + "1" * 64, "sha256:" + "2" * 64)
INPUT_DIGEST = "sha256:" + "3" * 64


def claim_for(root: Path) -> ClaimResult:
    resources = ResourceRequest(cpus=1, memory_mib=2048, timeout_s=300)
    job = JobRecord(
        job_id=JOB,
        scope=SCOPE,
        subject=SCOPE.owner,
        idempotency_key="unit-p3",
        request_hash="sha256:test",
        request=dict(
            POLICY.approved_payload("fifo_sim", stage="verify", params={}),
            evidence_root=str(root),
            design_binding=REFERENCE.payload(),
            design_input_digest=INPUT_DIGEST,
        ),
        state=JobState.RUNNING,
        requested=resources,
        approved=resources,
        attempt=1,
        fencing_token=3,
        queued_at=NOW,
        deadline_at=NOW + timedelta(hours=1),
    )
    return ClaimResult(
        job=job,
        attempt=AttemptRecord(
            attempt_id="b" * 32,
            job_id=JOB,
            attempt=1,
            fencing_token=3,
            worker_id="unit-worker",
            host_id="unit-host",
            state=JobState.RUNNING,
            started_at=NOW,
        ),
        lease=LeaseRecord(
            lease_id="c" * 32,
            job_id=JOB,
            attempt=1,
            fencing_token=3,
            scope_key=SCOPE.scope_key,
            tenant=SCOPE.tenant,
            subject=SCOPE.owner,
            host_id="unit-host",
            cpus=1,
            memory_mib=2048,
            acquired_at=NOW,
        ),
        worker=WorkerRecord(
            worker_id="unit-worker",
            host_id="unit-host",
            state=WorkerState.ACTIVE,
            capacity_cpus=1,
            capacity_memory_mib=2048,
            started_at=NOW,
            heartbeat_at=NOW,
            expires_at=NOW + timedelta(minutes=1),
        ),
    )


class MemoryDatabase:
    """保留真实 Store 的 SQL 分支，仅替代数据库传输。"""

    def __init__(self) -> None:
        self.row = dict(
            job_id=JOB, scope_key=SCOPE.scope_key, fencing_token=3, attempt=1, state="RUNNING"
        )
        self.writes = []

    def ensure_schema(self):
        return None

    @contextmanager
    def transaction(self):
        yield self

    def fetch_one(self, conn, sql, params):
        assert "FOR UPDATE" in sql
        return self.row

    def execute(self, conn, sql, params):
        self.writes.append((sql, params))
        return 1


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "scratch" / "job"
    root.mkdir(parents=True)
    monkeypatch.setattr("app.tools.eda.job_verdict.scratch_root", lambda: root.parent)
    claim = claim_for(root)
    record = ExecutionRecord(
        execution_id="d" * 32,
        job_id=JOB,
        attempt=1,
        fencing_token=3,
        scope=SCOPE,
        subject=SCOPE.owner,
        stage="verify",
        container_id="e" * 64,
        container_name="cda-aaaaaaaaaaaa-a1-f3",
        image_reference="sha256:image",
        image_id="sha256:image",
        state=ContainerState.EXITED,
        approved_cpus=1,
        approved_memory_mib=2048,
        exit_code=0,
    )
    inspection = ContainerInspection(
        container_id=record.container_id,
        name=record.container_name,
        image_id=record.image_id,
        state=ContainerState.EXITED,
        exit_code=0,
        labels=design_binding_labels(REFERENCE),
    )
    native = ExecutionOutcome(
        record,
        inspection,
        False,
        LogChunk(text="PASS", captured_bytes=4),
        None,
        FailureClass.UNKNOWN,
        claim,
    )
    tool = ToolExecution(
        command_key="make.bundle_sim",
        argv=("make", "-f", "/src/app/tools/eda/simulation.mk"),
        exit_code=0,
        duration_s=1,
        cwd="/src/scratch/job",
    )
    (root / "execution.json").write_text(tool.model_dump_json())
    (root / "snapshot_input.sha256").write_text(INPUT_DIGEST, encoding="ascii")
    db = MemoryDatabase()
    artifacts = ArtifactStore(tmp_path / "artifacts")
    verdict = EnterpriseSimulationVerdict(artifacts, SimulationResultStore(db))
    return SimpleNamespace(root=root, native=native, db=db, verdict=verdict, tool=tool)


def xml_bytes(tests=7, child=""):
    return (
        "<testsuite>"
        + "".join(
            f'<testcase name="unit_{index}">{child if index == 0 else ""}</testcase>'
            for index in range(tests)
        )
        + "</testsuite>"
    ).encode()


@pytest.mark.parametrize(
    "tests,child,outcome",
    [
        (7, "", JobOutcome.PASSED),
        (7, "<failure/>", JobOutcome.FAILED),
        (7, "<error/>", JobOutcome.FAILED),
        (7, "<skipped/>", JobOutcome.BLOCKED),
        (6, "", JobOutcome.FAILED),
    ],
)
def test_same_design_legacy_and_enterprise_share_verdict(setup, tests, child, outcome):
    path = setup.root / "results.xml"
    path.write_bytes(xml_bytes(tests, child))
    shared = assess_results_xml(path, expected_tests=7)
    result = setup.verdict(setup.native)
    evidence = json.loads(setup.db.writes[0][1][13])
    legacy = SimulationSummary.from_counts(
        run_id=JOB,
        design="fifo",
        simulator="verilator",
        counts=shared.counts,
        results_xml=ArtifactRef.model_validate(evidence["results_xml"]["inner"]),
        expected_tests=7,
    )
    assert result.outcome is outcome
    assert legacy.verdict is shared.verdict
    sql, params = setup.db.writes[0]
    assert "platform_simulation_results" in sql
    assert params[6:10] == (
        tests,
        int(child in {"<failure/>", "<error/>"}),
        int(child == "<skipped/>"),
        7,
    )
    evidence = json.loads(params[13])
    assert evidence["verdict"] == legacy.verdict.value
    assert evidence["outcome"] == outcome.value
    assert evidence["results_xml"]["inner"]["checksum"].startswith("sha256:")


@pytest.mark.parametrize(
    "data",
    [
        None,
        b"",
        b"PASS",
        b"<testsuite/>",
        b'<testsuite tests="oops"><testcase/></testsuite>',
        b'<testsuite tests="1">' + b"<testcase/>" * 7 + b"</testsuite>",
        b'<!DOCTYPE testsuite [<!ENTITY x "fake">]><testsuite><testcase/></testsuite>',
    ],
)
def test_missing_or_invalid_xml_never_passes_even_exit_zero(setup, data):
    if data is not None:
        (setup.root / "results.xml").write_bytes(data)
    assert setup.verdict(setup.native).outcome is JobOutcome.BLOCKED
    assert json.loads(setup.db.writes[0][1][13])["outcome"] == "BLOCKED"


@pytest.mark.parametrize(
    "kind,outcome",
    [
        ("no_execution", JobOutcome.BLOCKED),
        ("bad_execution", JobOutcome.BLOCKED),
        ("other_command", JobOutcome.BLOCKED),
        ("tool_exit", JobOutcome.BLOCKED),
        ("container_exit", JobOutcome.BLOCKED),
        ("timeout", JobOutcome.TIMEOUT),
        ("oom", JobOutcome.OOM),
        ("running", JobOutcome.BLOCKED),
        ("foreign_container", JobOutcome.BLOCKED),
        ("no_contract", JobOutcome.BLOCKED),
    ],
)
def test_pass_xml_requires_real_execution_and_binding(setup, kind, outcome):
    (setup.root / "results.xml").write_bytes(xml_bytes())
    native = setup.native
    if kind == "no_execution":
        (setup.root / "execution.json").rename(setup.root / "retained-execution.json")
    elif kind == "bad_execution":
        (setup.root / "execution.json").write_text("not JSON")
    elif kind in {"other_command", "tool_exit"}:
        changes = {"command_key": "make.run"} if kind == "other_command" else {"exit_code": 1}
        (setup.root / "execution.json").write_text(
            setup.tool.model_copy(update=changes).model_dump_json()
        )
    elif kind == "timeout":
        native = replace(native, timed_out=True)
    elif kind == "no_contract":
        request = dict(native.claim.job.request)
        request.pop("simulation")
        native = replace(
            native,
            claim=native.claim.model_copy(
                update={"job": native.claim.job.model_copy(update={"request": request})}
            ),
        )
    else:
        changes = {
            "container_exit": {"exit_code": 1},
            "oom": {"oom_killed": True},
            "running": {"state": ContainerState.RUNNING},
            "foreign_container": {"container_id": "foreign"},
        }[kind]
        native = replace(native, inspection=native.inspection.model_copy(update=changes))
    assert setup.verdict(native).outcome is outcome


@pytest.mark.parametrize(
    "key,value",
    [
        ("fencing_token", 4),
        ("attempt", 2),
        ("scope_key", "other/project/workspace"),
        ("state", "FINISHED"),
    ],
)
def test_database_rejects_stale_or_cross_scope_evidence(setup, key, value):
    (setup.root / "results.xml").write_bytes(xml_bytes())
    setup.db.row[key] = value
    with pytest.raises(ConflictError):
        setup.verdict(setup.native)
    assert setup.db.writes == []


def test_symlink_and_oversize_xml_rejected(setup):
    target = setup.root.parent / "other.xml"
    target.write_bytes(xml_bytes())
    path = setup.root / "results.xml"
    path.symlink_to(target)
    assert setup.verdict(setup.native).outcome is JobOutcome.BLOCKED
    with pytest.raises(SimulationResultError):
        assess_results_xml(path, expected_tests=7)


def test_xml_size_budget_is_shared(setup, monkeypatch):
    path = setup.root / "results.xml"
    path.write_bytes(xml_bytes())
    monkeypatch.setattr("app.tools.eda.results_xml.MAX_XML_BYTES", 10)
    with pytest.raises(SimulationResultError):
        assess_results_xml(path, expected_tests=7)
    assert setup.verdict(setup.native).outcome is JobOutcome.BLOCKED


@pytest.mark.parametrize("fault,reason", [
    ("no_reference", "DESIGN_BINDING_REQUIRED"),
    ("no_row", "DESIGN_BINDING_REQUIRED"),
    ("payload_extra", "DESIGN_BINDING_INVALID"),
    ("snapshot_changed", "DESIGN_BINDING_INVALID"),
    ("argv_changed", "DESIGN_BINDING_INVALID"),
])
def test_preflight_rejects_without_creating_container_or_workspace(setup, monkeypatch, fault, reason):
    claim = setup.native.claim
    approved = POLICY.approved_payload("fifo_sim", stage="verify", params={})
    request = dict(approved, design_binding=REFERENCE.payload())
    fingerprint = bound_request_hash(
        approved, revision_id=REFERENCE.design_revision_id, snapshot_hash=REFERENCE.snapshot_hash,
        resources=claim.job.requested,
    )
    if fault == "no_reference":
        request.pop("design_binding")
    if fault == "payload_extra":
        request["design_binding"]["inputs"] = []
    if fault == "snapshot_changed":
        request["design_binding"]["snapshot_hash"] = "sha256:" + "4" * 64
    if fault == "argv_changed":
        request["argv"] = ["/bin/true"]
    claim = claim.model_copy(update={
        "job": claim.job.model_copy(update={"request": request, "request_hash": fingerprint, "base_run_id": "parent"})
    })

    def missing(**kwargs):
        assert fault == "no_row"
        assert kwargs == {"scope": SCOPE, "run_id": JOB, "reference": REFERENCE}
        raise ResourceNotFoundError("绑定不存在", run_id=JOB)

    def unexpected(*args, **kwargs):
        pytest.fail("拒绝路径不得创建工作区或容器")

    monkeypatch.setattr(RunWorkspace, "create", unexpected)
    result = PreparedJobExecutor(unexpected, POLICY, SimpleNamespace(verify=missing))(claim)
    assert (result.outcome, result.reason, result.stop_confirmed_by) == (JobOutcome.BLOCKED, reason, "worker_preflight")


def test_mismatched_input_receipt_cannot_pass(setup):
    (setup.root / "results.xml").write_bytes(xml_bytes())
    (setup.root / "snapshot_input.sha256").write_text(REFERENCE.snapshot_hash, encoding="ascii")
    assert setup.verdict(setup.native).outcome is JobOutcome.BLOCKED
    evidence = json.loads(setup.db.writes[0][1][13])
    assert evidence["provenance_status"] == "unverified"
    assert evidence["snapshot_hash"] == REFERENCE.snapshot_hash


def test_local_image_id_and_nanocpus_supported():
    image = "sha256:" + "1" * 64
    assert HostSandboxController._digest_reference("local:tag", image, ()) == image
    observed = _parse_inspection(
        {
            "Id": "c",
            "Image": image,
            "State": {"Status": "exited", "ExitCode": 0},
            "HostConfig": {"NanoCpus": 2_000_000_000, "Memory": 2048 * 1024 * 1024},
        },
        "c",
    )
    assert observed.cpu_quota == 200_000


def test_verdict_storage_failure_cannot_return_passed(setup, monkeypatch):
    (setup.root / "results.xml").write_bytes(xml_bytes())

    def fail(*args):
        raise ConflictError("落库失败")

    monkeypatch.setattr(setup.verdict.results, "save", fail)
    with pytest.raises(ConflictError):
        setup.verdict(setup.native)


def test_managed_executor_has_network_none_and_no_pull(setup, monkeypatch):
    from app.runtime.whitelist import CommandRegistry

    argv = CommandRegistry().build("docker.create", positionals=("local:tag", "/bin/true"))
    assert "--network=none" in argv
    assert "--read-only" in argv
    assert "--rm" not in argv
    controller = SimpleNamespace(
        resolve_image=lambda image, pull: (_ for _ in ()).throw(ConfigurationError(f"pull={pull}"))
    )
    managed = ManagedDockerExecutor(
        controller,
        None,
        image="local:tag",
        executions=None,
        metrics=None,
        events=None,
        verdict=setup.verdict,
        log_root=setup.root,
        allow_image_pull=False,
    )
    with pytest.raises(ConfigurationError, match="pull=False"):
        managed(setup.native.claim)


@pytest.mark.parametrize("revoke_at", [1, 2, 3, 4, 5])
def test_guarded_managed_executor_checks_authority_at_each_boundary(setup, monkeypatch, revoke_at):
    controller, executions, events, verdict = (Mock() for _ in range(4))
    state = ContainerState.CREATED
    checks = 0

    def ensure_current():
        nonlocal checks
        checks += 1
        if checks >= revoke_at:
            raise ConflictError("synthetic revocation")

    def transition(value):
        def apply(*args):
            nonlocal state
            state = value
        return apply

    controller.resolve_image.return_value = SimpleNamespace(image_id=setup.native.execution.image_id)
    controller.start.side_effect = transition(ContainerState.RUNNING)
    controller.stop.side_effect = transition(ContainerState.EXITED)
    controller.sample.side_effect = transition(ContainerState.EXITED)
    controller.inspect.side_effect = lambda _: setup.native.inspection.model_copy(update={"state": state})
    controller.capture_logs.return_value = SimpleNamespace(truncated=False, dropped_bytes=0)
    controller.preview_logs.return_value = setup.native.log
    executions.begin.return_value = executions.finish.return_value = setup.native.execution
    monkeypatch.setattr("app.sandbox.executor.time.sleep", lambda _: None)
    managed = ManagedDockerExecutor(
        controller, None, image="local:tag", executions=executions, metrics=Mock(), events=events,
        verdict=Mock(), log_root=setup.root, allow_image_pull=False,
    )
    result = managed.run_guarded(setup.native.claim, run_id="a" * 31 + "b", ensure_current=ensure_current,
                                 verdict=verdict)
    assert result.outcome is JobOutcome.INTERRUPTED
    verdict.assert_not_called()
    assert controller.create.called is (revoke_at >= 3)
    assert controller.start.called is (revoke_at >= 4)
    assert controller.stop.called is (revoke_at in {3, 4})
    assert all(call.kwargs["run_id"] == "a" * 31 + "b" for call in events.append_now.call_args_list)
    assert result.stop_confirmed_by == ("host_sandbox_controller" if revoke_at >= 3 else "unified_runtime_preflight")


def test_guarded_managed_executor_rejects_unapproved_image_before_create(setup):
    controller, events, executions, verdict = (Mock() for _ in range(4))
    controller.resolve_image.return_value = SimpleNamespace(image_id="sha256:" + "b" * 64)
    managed = ManagedDockerExecutor(
        controller, None, image="local:tag", executions=executions, metrics=Mock(), events=events,
        verdict=verdict, log_root=setup.root, allow_image_pull=False,
    )
    result = managed.run_guarded(
        setup.native.claim, run_id="a" * 32, ensure_current=Mock(), verdict=verdict,
        approved_image_id="sha256:" + "a" * 64,
    )
    assert result.outcome is JobOutcome.BLOCKED
    assert result.reason == "approved_image_mismatch"
    assert result.stop_confirmed_by == "unified_runtime_preflight"
    controller.resolve_image.assert_called_once_with("local:tag", pull=False)
    controller.create.assert_not_called()
    executions.begin.assert_not_called()
    verdict.assert_not_called()


@pytest.mark.parametrize("available", [True, False])
def test_compiler_probe_fallback_or_not_installed(available):
    from app.tools.eda.build import CXX_PROBES, _tool_version

    calls = []

    def run(key, **kwargs):
        calls.append(key)
        if key == "cxx.version" or not available:
            raise ToolNotInstalledError("编译器缺失")
        return ToolExecution(
            command_key=key,
            argv=("cxx", "--version"),
            exit_code=0,
            stdout="真实版本测试夹具",
            duration_s=0,
        )

    executor = SimpleNamespace(run=run)
    if available:
        assert _tool_version(executor, CXX_PROBES) == "真实版本测试夹具"
    else:
        with pytest.raises(ToolNotInstalledError):
            _tool_version(executor, CXX_PROBES)
    assert calls == list(CXX_PROBES)


def test_failed_version_probe_is_unsupported():
    from app.tools.eda.build import CXX_PROBES, _tool_version

    executor = SimpleNamespace(
        run=lambda key, **kwargs: ToolExecution(
            command_key=key, argv=("cxx", "--version"), exit_code=1, duration_s=0
        )
    )
    with pytest.raises(UnsupportedToolError):
        _tool_version(executor, CXX_PROBES)


def managed_fixture(setup, monkeypatch, *, state=ContainerState.EXITED):
    ref = SimpleNamespace(
        container_id=setup.native.inspection.container_id, image=setup.native.inspection.image_id
    )
    finishes = []
    inspection = setup.native.inspection.model_copy(update={"state": state})
    controller = SimpleNamespace(
        resolve_image=lambda image, pull: SimpleNamespace(image_id=ref.image),
        create=lambda spec, image: ref,
        start=lambda ref: None,
        verify_observed=lambda ref, spec: None,
        inspect=lambda ref: inspection,
        sample=lambda ref: None,
        stop=lambda ref: SimpleNamespace(stopped=False),
        capture_logs=lambda ref, sink: SimpleNamespace(truncated=False, dropped_bytes=0),
        preview_logs=lambda sink: setup.native.log,
        # 默认 cleanup=True：证据收口后控制器会删除容器，替身必须提供该入口。
        remove=lambda ref: None,
    )

    def finish(execution_id, **kwargs):
        finishes.append(kwargs)
        return setup.native.execution

    managed = ManagedDockerExecutor(
        controller,
        None,
        image="local:tag",
        log_root=setup.root,
        executions=SimpleNamespace(
            begin=lambda **kwargs: setup.native.execution,
            mark_running=lambda *args, **kwargs: None,
            finish=finish,
        ),
        metrics=SimpleNamespace(record=lambda *args: None),
        events=SimpleNamespace(append_now=lambda **kwargs: None),
        verdict=setup.verdict,
        allow_image_pull=False,
    )
    return managed, finishes


def test_managed_log_root_does_not_follow_working_directory(setup, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    executor = ManagedDockerExecutor(
        Mock(), None, image="local:tag", executions=Mock(), metrics=Mock(), events=Mock(),
        verdict=setup.verdict, log_root="worker-logs", allow_image_pull=False,
    )
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    assert executor._sink("tenant/project/workspace", "job", 2) == (
        tmp_path / "worker-logs" / "tenant_project_workspace" / "job" / "a2.log"
    )
    assert not (other / "worker-logs").exists()


def test_managed_refuses_to_start_when_container_binding_labels_do_not_match(setup, monkeypatch):
    managed, finishes = managed_fixture(setup, monkeypatch)
    observed = setup.native.inspection.model_copy(update={"labels": {}})
    monkeypatch.setattr(managed._controller, "inspect", lambda ref: observed)
    monkeypatch.setattr(managed._controller, "stop", lambda ref: SimpleNamespace(stopped=True))

    def unexpected_start(ref):
        pytest.fail("容器标签与绑定不符时不得启动")

    monkeypatch.setattr(managed._controller, "start", unexpected_start)
    with pytest.raises(DesignBindingInvalidError):
        managed(setup.native.claim)
    assert finishes[0]["state"] is ContainerState.EXITED


def test_managed_verdict_error_blocks_after_confirmed_stop(setup, monkeypatch):
    managed, finishes = managed_fixture(setup, monkeypatch)

    def fail(native):
        raise ConflictError("证据落库失败")

    managed._verdict = fail
    result = managed(setup.native.claim)
    assert result.outcome is JobOutcome.BLOCKED
    assert result.stop_confirmed_by == "host_sandbox_controller"
    assert finishes[0]["state"] is ContainerState.EXITED


def test_managed_stop_unconfirmed_never_finalizes_execution(setup, monkeypatch):
    managed, finishes = managed_fixture(setup, monkeypatch, state=ContainerState.RUNNING)
    clock = iter((0, 301))
    monkeypatch.setattr("app.sandbox.executor.time.monotonic", lambda: next(clock))
    with pytest.raises(IsolationUnavailableError):
        managed(setup.native.claim)
    assert finishes == []
    managed._abort(setup.native.execution, SimpleNamespace(container_id="test"), 3)
    assert finishes == []


@pytest.mark.parametrize("fail", [False, True])
def test_worker_cli_once_always_stops_registered_worker(monkeypatch, fail):
    from app.scheduling import serve

    calls = []

    def run_once():
        calls.append("run_once")
        if fail:
            raise ConfigurationError("执行失败")
        return None

    worker = SimpleNamespace(
        start=lambda: calls.append("start"), run_once=run_once, stop=lambda: calls.append("stop")
    )
    monkeypatch.setattr(serve, "env_file_path", lambda path: None)
    monkeypatch.setattr(serve, "build_worker", lambda **kwargs: worker)
    monkeypatch.setattr(serve.signal, "signal", lambda *args: None)
    args = ["--image", "local:tag", "--once"]
    if fail:
        with pytest.raises(ConfigurationError):
            serve.main(args)
    else:
        assert serve.main(args) == 0
    assert calls == ["start", "run_once", "stop"]


def test_worker_cli_explicit_workspace_never_builds_legacy_runtime(monkeypatch):
    from app.scheduling import serve

    worker = Mock()
    worker.run_once.return_value = None
    legacy, unified = Mock(), Mock(return_value=worker)
    monkeypatch.setattr(serve, "env_file_path", lambda _: None)
    monkeypatch.setattr(serve, "build_worker", legacy)
    monkeypatch.setattr(serve, "build_unified_worker", unified)
    monkeypatch.setattr(serve.signal, "signal", lambda *args: None)
    assert serve.main(["--unified-workspace", "t", "p", "w", "--image", "local:tag", "--once"]) == 0
    legacy.assert_not_called()
    assert unified.call_args.kwargs["workspace"] == ("t", "p", "w")
    worker.run_once.assert_called_once_with()
    worker.stop.assert_called_once_with()
