"""受管容器与运行观测模型（C 批）。

原则：

* ``observed`` 只能来自容器 inspect/stats 的真实输出，缺失即 ``None`` 或 ``unknown``；
* ``sampled_max`` 是采样最大值，不冒充内核峰值；
* 退出码 137 本身不判 OOM，必须由 OOMKilled/事件支持；
* 失败分类默认 ``unknown``，非零退出码不能一概归为 RTL 逻辑失败。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.design.binding import DesignBindingRef

#: 受管容器名：``cda-<job 前 12>-a<attempt>-f<fencing>``，只允许小写与数字。
CONTAINER_NAME_PATTERN = re.compile(r"^cda-[0-9a-f]{6,12}-a[0-9]{1,3}-f[0-9]{1,12}$")

#: 默认日志预算：每次 execution 合计 64 MiB（原生报告不计入）。
DEFAULT_LOG_BUDGET_BYTES = 64 * 1024 * 1024
DEFAULT_LOG_TAIL_LINES = 5000

#: 受管容器标签（全部由服务端写入，不接受客户端提供）。
LABEL_MANAGED = "cda.managed"
LABEL_JOB = "cda.job"
LABEL_ATTEMPT = "cda.attempt"
LABEL_FENCING = "cda.fencing"
LABEL_SCOPE = "cda.scope"
LABEL_TENANT = "cda.tenant"
LABEL_OWNER = "cda.owner"
LABEL_SUBJECT = "cda.subject"


def design_binding_labels(reference: DesignBindingRef) -> dict[str, str]:
    return {
        "cda.design_revision": reference.design_revision_id,
        "cda.snapshot_hash": reference.snapshot_hash,
        "cda.binding_checksum": reference.binding_checksum,
    }


TERMINAL_EXIT_HINTS = 137


class ContainerState(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    EXITED = "exited"
    DEAD = "dead"
    UNKNOWN = "unknown"


class FailureClass(StrEnum):
    """计划要求的最小分类集合；``UNKNOWN`` 表示没有足够证据。"""

    ASSERTION_FAILURE = "assertion_failure"
    COMPILE_ERROR = "compile_error"
    TIMEOUT = "timeout"
    OOM = "oom"
    NOT_INSTALLED = "not_installed"
    LICENSE_UNAVAILABLE = "license_unavailable"
    PROTOCOL_ERROR = "protocol_error"
    IMAGE_ERROR = "image_error"
    INTERRUPTED = "interrupted"
    EVIDENCE_INVALID = "evidence_invalid"
    UNKNOWN = "unknown"


class MountSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    host_path: str
    container_path: str
    read_only: bool = True


class ContainerSpec(BaseModel):
    """一次 execution 的容器创建参数；全部由服务端从批准上下文派生。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    job_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    attempt: int = Field(ge=1, le=999)
    fencing_token: int = Field(ge=1)
    tenant: str
    project: str
    workspace: str
    subject: str
    owner: str
    image: str
    argv: tuple[str, ...]
    mounts: tuple[MountSpec, ...] = ()
    cpus: int = Field(ge=1, le=8)
    memory_mib: int = Field(ge=512, le=16 * 1024)
    memory_swap_mib: int | None = Field(default=None, ge=0, le=32 * 1024)
    pids_limit: int = Field(default=256, ge=16, le=65536)
    workdir: str = "/"
    design_binding: DesignBindingRef | None = None
    #: 容器内运行用户；宿主 uid:gid（Linux/WSL）。
    user: str = Field(default="", pattern=r"^(?:\d{1,6}:\d{1,6})?$")
    #: seccomp 配置文件路径（空 = Docker 默认）
    seccomp_profile: str = ""

    def container_name(self) -> str:
        return container_name(self.job_id, self.attempt, self.fencing_token)

    def labels(self) -> dict[str, str]:
        return {
            LABEL_MANAGED: "1",
            LABEL_JOB: self.job_id,
            LABEL_ATTEMPT: str(self.attempt),
            LABEL_FENCING: str(self.fencing_token),
            LABEL_SCOPE: f"{self.tenant}/{self.project}/{self.workspace}",
            LABEL_TENANT: self.tenant,
            LABEL_OWNER: self.owner,
            LABEL_SUBJECT: self.subject,
            **(design_binding_labels(self.design_binding) if self.design_binding else {}),
        }


def container_name(job_id: str, attempt: int, fencing_token: int) -> str:
    name = f"cda-{job_id[:12]}-a{attempt}-f{fencing_token}"
    if not CONTAINER_NAME_PATTERN.match(name):
        raise ValueError(f"非法容器名: {name!r}")
    return name


class ContainerRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    container_id: str
    name: str
    image: str
    labels: dict[str, str] = Field(default_factory=dict)

    def job_id(self) -> str | None:
        return self.labels.get(LABEL_JOB)


class RuntimeObservation(BaseModel):
    """Docker 实际配置的无密钥投影，不保存环境值、宿主路径或容器名。"""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)
    argv: tuple[str, ...] = Field(min_length=1, max_length=64)
    workdir: str = Field(min_length=1, max_length=256)
    user: str = Field(pattern=r"^\d{1,6}:\d{1,6}$")
    mount_targets: tuple[tuple[str, bool], ...] = Field(max_length=16)
    env_digest: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    runtime: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,64}$")
    nano_cpus: int = Field(gt=0)
    memory_bytes: int = Field(gt=0)
    memory_swap_bytes: int = Field(ge=-1)
    pids_limit: int = Field(gt=0)

    def matches_spec(self, spec: ContainerSpec) -> bool:
        return (self.argv == spec.argv and self.workdir == spec.workdir and self.user == spec.user
                and not self.user.startswith("0:")
                and self.mount_targets == tuple(sorted((m.container_path, m.read_only) for m in spec.mounts))
                and self.nano_cpus == spec.cpus * 10**9 and self.memory_bytes == spec.memory_mib * 1024**2
                and self.pids_limit == spec.pids_limit)


class ContainerInspection(BaseModel):
    """来自 ``docker inspect`` 的真实状态；字段缺失保持 ``None``。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    container_id: str
    name: str
    image_id: str
    image_digests: tuple[str, ...] = ()
    state: ContainerState
    exit_code: int | None = None
    oom_killed: bool | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    memory_limit_bytes: int | None = None
    cpu_quota: int | None = None
    raw_state_keys: tuple[str, ...] = ()
    runtime_observation: RuntimeObservation | None = None

    def exited_without_report(self) -> bool:
        return self.state in {ContainerState.EXITED, ContainerState.DEAD} and self.exit_code is None


class ResourceSample(BaseModel):
    """一次 ``docker stats --no-stream`` 采样（不是内核峰值）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    container_id: str
    sampled_at: datetime
    cpu_percent: float | None = None
    cpus_used: float | None = None
    memory_used_mib: int | None = None
    memory_limit_mib: int | None = None
    pids: int | None = None
    source: str = "docker_stats"
    #: 采样区间内的最大值标记；没有连续采样时为 False。
    sampled_max: bool = False


class LogChunk(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    captured_bytes: int
    truncated: bool = False
    dropped_bytes: int = 0
    source: str = "docker_logs"


class StopReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    container_id: str
    stopped: bool
    escalated: bool = False
    waited_s: float = 0.0
    confirmed_by: str = "host_sandbox_controller"
    detail: str = ""


class ObservedResources(BaseModel):
    """容器 inspect 观测到的实际资源上限；与 approved 不一致时必须拒绝执行。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cpus: float | None = None
    memory_mib: int | None = None
    source: str = "container_inspect"

    def matches(self, *, cpus: int, memory_mib: int) -> bool:
        if self.cpus is None or self.memory_mib is None:
            return False
        return abs(self.cpus - cpus) < 0.01 and self.memory_mib == memory_mib


def observed_from_inspection(inspection: ContainerInspection) -> ObservedResources:
    cpus = None if inspection.cpu_quota is None else inspection.cpu_quota / 100_000
    memory = (
        None
        if inspection.memory_limit_bytes is None
        else int(round(inspection.memory_limit_bytes / (1024 * 1024)))
    )
    return ObservedResources(cpus=cpus, memory_mib=memory)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def classify_failure(
    *,
    exit_code: int | None,
    timed_out: bool = False,
    oom_killed: bool | None = None,
    log_text: str = "",
    image_error: bool = False,
    interrupted: bool = False,
) -> FailureClass:
    """按证据分类；证据不足一律 ``UNKNOWN``，不把非零退出码直接归为 RTL 失败。"""

    if image_error:
        return FailureClass.IMAGE_ERROR
    if interrupted:
        return FailureClass.INTERRUPTED
    if timed_out:
        return FailureClass.TIMEOUT
    if oom_killed:
        # 只有 daemon 报告的 OOMKilled 才算；退出码 137 本身不够。
        return FailureClass.OOM
    lowered = log_text[-20000:].lower()
    if "license" in lowered and ("denied" in lowered or "unavailable" in lowered):
        return FailureClass.LICENSE_UNAVAILABLE
    if "command not found" in lowered or "no such file or directory" in lowered:
        return FailureClass.NOT_INSTALLED
    if "assertion" in lowered and ("failed" in lowered or "error" in lowered):
        return FailureClass.ASSERTION_FAILURE
    if "syntax error" in lowered or "compile error" in lowered or "%error" in lowered:
        return FailureClass.COMPILE_ERROR
    if exit_code == TERMINAL_EXIT_HINTS and oom_killed is False:
        # 137 且明确不是 OOM：更可能是被外部杀死，不能宣称 RTL 失败。
        return FailureClass.UNKNOWN
    return FailureClass.UNKNOWN


__all__ = [
    "CONTAINER_NAME_PATTERN",
    "DEFAULT_LOG_BUDGET_BYTES",
    "DEFAULT_LOG_TAIL_LINES",
    "LABEL_ATTEMPT",
    "LABEL_FENCING",
    "LABEL_JOB",
    "LABEL_MANAGED",
    "LABEL_OWNER",
    "LABEL_SCOPE",
    "LABEL_SUBJECT",
    "LABEL_TENANT",
    "ContainerInspection",
    "ContainerRef",
    "ContainerSpec",
    "ContainerState",
    "FailureClass",
    "LogChunk",
    "MountSpec",
    "ObservedResources",
    "ResourceSample",
    "StopReport",
    "classify_failure",
    "container_name",
    "observed_from_inspection",
]
