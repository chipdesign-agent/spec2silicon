"""C 批受管沙箱与事件流的纯逻辑测试（不启动 Docker、不连数据库）。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.errors import (
    CommandNotAllowedError,
    ConfigurationError,
    InvalidRequestError,
    ResourceNotFoundError,
    ToolNotInstalledError,
)
from app.events.store import RunEvent, format_keepalive, parse_last_event_id
from app.runtime.whitelist import CommandRegistry
from app.sandbox.controller import _matches_bind_sources, _runtime_observation
from app.sandbox.models import (
    ContainerInspection,
    ContainerSpec,
    ContainerState,
    FailureClass,
    MountSpec,
    classify_failure,
    container_name,
    observed_from_inspection,
)
from app.sandbox.recovery import SandboxRecovery
from app.sandbox.storage import ExecutionRecord
from app.scheduling.commands import JobCommandPolicy
from app.security.scope import ResourceScope

JOB_ID = "0123456789abcdef0123456789abcdef"
IMAGE = "cda/eda@sha256:0123456789abcdef"


def _spec(**overrides: object) -> ContainerSpec:
    values: dict[str, object] = {
        "job_id": JOB_ID,
        "attempt": 1,
        "fencing_token": 3,
        "tenant": "acme",
        "project": "p1",
        "workspace": "w1",
        "subject": "user:alice",
        "owner": "user:alice",
        "image": IMAGE,
        "argv": ("python", "-m", "pytest"),
        "cpus": 2,
        "memory_mib": 2048,
    }
    values.update(overrides)
    return ContainerSpec(**values)  # type: ignore[arg-type]


def test_container_name_carries_job_attempt_and_fencing() -> None:
    assert container_name(JOB_ID, 2, 7) == "cda-0123456789ab-a2-f7"
    with pytest.raises(ValueError):
        container_name("not-a-hex-id", 1, 1)


def test_container_spec_labels_are_server_side() -> None:
    spec = _spec()
    labels = spec.labels()
    assert labels["cda.managed"] == "1"
    assert labels["cda.job"] == JOB_ID
    assert labels["cda.scope"] == "acme/p1/w1"
    assert labels["cda.attempt"] == "1"
    assert spec.container_name() == "cda-0123456789ab-a1-f3"


def test_observed_resources_must_match_approved() -> None:
    inspection = ContainerInspection(
        container_id="c1",
        name="cda-0123456789ab-a1-f3",
        image_id="sha256:image",
        state=ContainerState.RUNNING,
        cpu_quota=200_000,
        memory_limit_bytes=2048 * 1024 * 1024,
    )
    observed = observed_from_inspection(inspection)
    assert observed.matches(cpus=2, memory_mib=2048)
    assert not observed.matches(cpus=4, memory_mib=2048)
    assert not observed.matches(cpus=2, memory_mib=4096)


def _inspect_config() -> dict:
    return {
        "HostConfig": {"NetworkMode": "none", "ReadonlyRootfs": True, "Privileged": False, "CapDrop": ["ALL"],
                       "SecurityOpt": ["no-new-privileges"], "Tmpfs": {"/tmp": "rw,noexec,nosuid,size=64m"},
                       "PidMode": "", "IpcMode": "private", "UTSMode": "", "Runtime": "runc",
                       "NanoCpus": 2_000_000_000, "Memory": 2_147_483_648, "MemorySwap": 4_294_967_296,
                       "PidsLimit": 256},
        "Config": {"Cmd": ["python", "-m", "pytest"], "Env": ["PATH=/image/bin"],
                   "WorkingDir": "/src", "User": "1000:1000"},
        "Mounts": [{"Type": "bind", "Source": "/host/fixed", "Destination": "/src/design", "RW": False,
                    "Propagation": "rprivate"},
                   {"Type": "bind", "Source": "/host/output", "Destination": "/src/scratch", "RW": True,
                    "Propagation": "rprivate"}],
    }


@pytest.mark.parametrize("key,value", [("ReadonlyRootfs", False), ("NetworkMode", "host"), ("PidMode", "host"),
                                       ("SecurityOpt", None), ("Tmpfs", {}), ("PidsLimit", None)])
def test_runtime_projection_requires_observed_isolation(key, value) -> None:
    raw = _inspect_config()
    assert _runtime_observation(raw) is not None
    raw["HostConfig"][key] = value
    assert _runtime_observation(raw) is None


@pytest.mark.parametrize("change", ["source", "readonly", "extra", "propagation"])
def test_runtime_mounts_require_exact_sources(change: str) -> None:
    raw = _inspect_config()
    mounts = raw["Mounts"]
    expected = (MountSpec(host_path="/host/fixed", container_path="/src/design"),
                MountSpec(host_path="/host/output", container_path="/src/scratch", read_only=False))
    spec = _spec(user="1000:1000", workdir="/src", mounts=expected)
    observation = _runtime_observation(raw)
    assert observation is not None and observation.matches_spec(spec) and _matches_bind_sources(mounts, expected)
    assert "/host" not in observation.model_dump_json() and "PATH=" not in observation.model_dump_json()
    if change == "source":
        mounts[0]["Source"] = "/host/other"
    elif change == "readonly":
        mounts[0]["RW"] = True
    elif change == "extra":
        mounts.append(dict(mounts[0], Destination="/src/app"))
    else:
        mounts[0]["Propagation"] = "shared"
    assert not _matches_bind_sources(mounts, expected)


@pytest.mark.parametrize("oom_killed", [False, None])
def test_exit_code_137_alone_is_not_oom(oom_killed: bool | None) -> None:
    # 137 只说明进程被信号杀死；没有 OOMKilled 证据时不得宣称 OOM。
    assert classify_failure(exit_code=137, oom_killed=oom_killed) is FailureClass.UNKNOWN


def test_classify_failure_prefers_explicit_evidence() -> None:
    assert classify_failure(exit_code=1, timed_out=True) is FailureClass.TIMEOUT
    assert classify_failure(exit_code=137, oom_killed=True) is FailureClass.OOM
    assert (
        classify_failure(exit_code=1, log_text="ASSERTION FAILED: fifo.dout")
        is FailureClass.ASSERTION_FAILURE
    )
    assert (
        classify_failure(exit_code=1, log_text="syntax error near always")
        is FailureClass.COMPILE_ERROR
    )


def test_docker_create_rejects_privileged_and_host_network() -> None:
    registry = CommandRegistry()
    with pytest.raises(CommandNotAllowedError):
        registry.build("docker.create", flags=("--privileged",), positionals=(IMAGE,))
    with pytest.raises(CommandNotAllowedError):
        registry.build("docker.create", flags=("--network=host",), positionals=(IMAGE,))
    with pytest.raises(CommandNotAllowedError):
        registry.build("docker.create", flags=("--device=/dev/kvm",), positionals=(IMAGE,))


def test_docker_create_keeps_isolation_flags_and_bounded_limits() -> None:
    registry = CommandRegistry()
    argv = registry.build(
        "docker.create",
        flags=("--cpus=2", "--memory=2048m", "--pids-limit=128"),
        positionals=(IMAGE, "python", "-m", "pytest"),
    )
    assert argv[:3] == ["docker", "create", "--read-only"]
    assert "--network=none" in argv
    assert "--cap-drop=ALL" in argv
    assert "--security-opt=no-new-privileges" in argv
    assert argv[-4:] == [IMAGE, "python", "-m", "pytest"]


def test_docker_create_rejects_dash_prefixed_image_reference() -> None:
    registry = CommandRegistry()
    with pytest.raises(CommandNotAllowedError):
        registry.build("docker.create", positionals=("-evil",))


def test_run_event_sse_frame_has_id_event_and_json_data() -> None:
    event = RunEvent(
        run_id=JOB_ID,
        seq=3,
        kind="job_finished",
        payload={"outcome": "PASSED"},
        job_id=JOB_ID,
        created_at=datetime(2026, 11, 22, tzinfo=UTC),
    )
    frame = event.as_sse()
    assert frame.startswith("id: 3\nevent: job_finished\ndata: ")
    assert '"outcome":"PASSED"' in frame
    assert frame.endswith("\n\n")


def test_keepalive_and_last_event_id_parsing() -> None:
    assert format_keepalive() == ": keepalive\n\n"
    assert parse_last_event_id(None) == 0
    assert parse_last_event_id("7") == 7
    with pytest.raises(InvalidRequestError):
        parse_last_event_id("abc")


def test_command_policy_fails_closed_when_unregistered() -> None:
    policy = JobCommandPolicy()
    assert policy.names() == ()
    with pytest.raises(ToolNotInstalledError):
        policy.argv_for("verify")


def test_command_policy_resolves_only_registered_argv() -> None:
    policy = JobCommandPolicy({"verify": ["python", "-m", "pytest"]})
    assert policy.argv_for("verify") == ("python", "-m", "pytest")
    with pytest.raises(InvalidRequestError):
        policy.argv_for("../verify")


def test_command_policy_rejects_shell_metacharacters() -> None:
    with pytest.raises(ConfigurationError):
        JobCommandPolicy({"verify": ["python", "-m", "pytest; rm -rf /"]})
    with pytest.raises(ConfigurationError):
        JobCommandPolicy({"Verify": ["python"]})


# --------------------------------------------------------------------------- 恢复


def _execution(**overrides: object) -> ExecutionRecord:
    values: dict[str, object] = {
        "execution_id": "a" * 32,
        "job_id": JOB_ID,
        "attempt": 1,
        "fencing_token": 3,
        "scope": ResourceScope.workspace_scope("acme", "p1", "w1", "user:alice"),
        "subject": "user:alice",
        "stage": "verify",
        "container_id": "c1",
        "container_name": "cda-0123456789ab-a1-f3",
        "image_reference": IMAGE,
        "image_id": "sha256:image",
        "state": ContainerState.RUNNING,
        "approved_cpus": 2,
        "approved_memory_mib": 2048,
    }
    values.update(overrides)
    return ExecutionRecord(**values)  # type: ignore[arg-type]


def _inspection(
    container_id: str = "c1", state: ContainerState = ContainerState.RUNNING, **extra: object
) -> ContainerInspection:
    values: dict[str, object] = {
        "container_id": container_id,
        "name": "cda-0123456789ab-a1-f3",
        "image_id": "sha256:image",
        "state": state,
    }
    values.update(extra)
    return ContainerInspection(**values)  # type: ignore[arg-type]


class _StubExecutions:
    """只实现恢复扫描用到的方法；没有 ``remove``，因此不可能偷偷删容器。"""

    def __init__(self, records: list[ExecutionRecord]) -> None:
        self._records = records
        self.finished: list[dict[str, object]] = []

    def known_container_ids(self, *, limit: int = 500) -> set[str]:
        return {
            item.container_id for item in self._records[:limit] if item.finished_at is None
        }

    def find_by_container(self, container_id: str) -> ExecutionRecord | None:
        for item in self._records:
            if item.container_id == container_id:
                return item
        return None

    def finish(self, execution_id: str, **kwargs: object) -> ExecutionRecord:
        self.finished.append({"execution_id": execution_id, **kwargs})
        return self._records[0]


class _StubController:
    def __init__(
        self,
        inspections: dict[str, ContainerInspection],
        orphans: tuple[ContainerInspection, ...] = (),
    ) -> None:
        self._inspections = inspections
        self._orphans = orphans

    def recoverable_orphans(self, known_ids: set[str]) -> tuple[ContainerInspection, ...]:
        return self._orphans

    def inspect(self, container_id: str) -> ContainerInspection:
        item = self._inspections.get(container_id)
        if item is None:
            raise ResourceNotFoundError("容器不存在", container=container_id)
        return item


def test_recovery_finalizes_exited_container_with_original_fencing() -> None:
    record = _execution()
    controller = _StubController(
        {"c1": _inspection(state=ContainerState.EXITED, exit_code=137, oom_killed=True)}
    )
    store = _StubExecutions([record])
    report = SandboxRecovery(controller, store).scan()  # type: ignore[arg-type]
    assert report.scanned == 1
    assert len(report.finalized) == 1
    assert report.finalized[0].failure_class is FailureClass.OOM
    assert store.finished[0]["execution_id"] == record.execution_id
    assert store.finished[0]["fencing_token"] == record.fencing_token
    assert store.finished[0]["state"] is ContainerState.EXITED


def test_recovery_only_reports_orphans() -> None:
    orphan = _inspection("c9", state=ContainerState.RUNNING)
    controller = _StubController({}, orphans=(orphan,))
    store = _StubExecutions([])
    report = SandboxRecovery(controller, store).scan()  # type: ignore[arg-type]
    assert report.scanned == 0
    assert report.orphans == (orphan,)
    assert store.finished == []


def test_recovery_keeps_unknown_when_container_disappeared() -> None:
    record = _execution()
    store = _StubExecutions([record])
    report = SandboxRecovery(_StubController({}), store).scan()  # type: ignore[arg-type]
    assert report.missing == (record.execution_id,)
    assert store.finished == []


def test_recovery_leaves_running_container_alone() -> None:
    record = _execution()
    controller = _StubController({"c1": _inspection()})
    store = _StubExecutions([record])
    report = SandboxRecovery(controller, store).scan()  # type: ignore[arg-type]
    assert report.still_running == (record.execution_id,)
    assert store.finished == []
