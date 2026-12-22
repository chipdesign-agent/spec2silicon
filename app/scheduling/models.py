"""企业调度模型（B 批）：作业、尝试、资源租约与配额。

约束来源（计划 B 批）：

* 提交时做静态校验、领取时再做实时校验，两者用**同一套** :class:`ResourceLimits`，
  避免同一请求在不同入口得到不同结论；
* 超限默认 422（带字段、最大值与约束来源），只有显式 ``accept_clamp`` 才裁剪并
  保存 requested/approved 差异；
* ``observed`` 只能来自容器 inspect（C 批），这里不伪造；
* 排队超时与执行超时都用 :class:`JobOutcome.TIMEOUT`，靠 ``reason`` 区分。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.errors import InvalidRequestError
from app.security.scope import ResourceScope

JOB_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
IDEMPOTENCY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
WORKER_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

#: 请求负载上限：这里是"调度参数"，不是 RTL/bundle 内容（内容走 Artifact）。
MAX_REQUEST_JSON = 64 * 1024
QUEUE_REASON_DEADLINE = "queue_deadline"
EXECUTION_TIMEOUT_REASON = "execution_timeout"

#: 默认排队 deadline 1h；队龄每 10min 提升一级；大任务等 10min 后预留资源。
DEFAULT_QUEUE_DEADLINE_S = 3600
AGING_INTERVAL_S = 600
RESERVE_AFTER_S = 600
LARGE_CPUS = 4
LARGE_MEMORY_MIB = 8 * 1024

#: 全局硬上限：比配置更宽会被这里截断，比配置更窄则按配置。
HARD_RESOURCE_LIMITS = (8, 24 * 1024 + 512, 3600)


class JobState(StrEnum):
    QUEUED = "QUEUED"
    PREPARING = "PREPARING"
    RUNNING = "RUNNING"
    FINALIZING = "FINALIZING"
    FINISHED = "FINISHED"


ACTIVE_STATES = (JobState.PREPARING, JobState.RUNNING, JobState.FINALIZING)


class JobOutcome(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    TIMEOUT = "TIMEOUT"
    OOM = "OOM"
    CANCELED = "CANCELED"
    INTERRUPTED = "INTERRUPTED"


class WorkerState(StrEnum):
    ACTIVE = "ACTIVE"
    LOST = "LOST"
    STOPPED = "STOPPED"


class ResourcePreset(StrEnum):
    LIGHT = "light"
    STANDARD = "standard"
    HIGH_MEMORY = "high_memory"


class ResourceRequest(BaseModel):
    """用户请求的资源（可自选整数，不是已探测的宿主配置）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cpus: int = Field(ge=1, le=8)
    memory_mib: int = Field(ge=512, le=16 * 1024)
    timeout_s: int = Field(ge=30, le=3600)

    def as_tuple(self) -> tuple[int, int, int]:
        return (self.cpus, self.memory_mib, self.timeout_s)


PRESETS: dict[ResourcePreset, ResourceRequest] = {
    ResourcePreset.LIGHT: ResourceRequest(cpus=1, memory_mib=2048, timeout_s=300),
    ResourcePreset.STANDARD: ResourceRequest(cpus=2, memory_mib=4096, timeout_s=900),
    ResourcePreset.HIGH_MEMORY: ResourceRequest(cpus=4, memory_mib=8192, timeout_s=1800),
}

#: 需要"预留机器"的大任务门槛。
def is_large(resources: ResourceRequest) -> bool:
    return resources.cpus >= LARGE_CPUS or resources.memory_mib >= LARGE_MEMORY_MIB


class ResourceLimits(BaseModel):
    """一次校验用的上限；``sources`` 记录每个上限来自哪条配置。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_cpus: int = Field(ge=1)
    max_memory_mib: int = Field(ge=512)
    max_timeout_s: int = Field(ge=30)
    sources: dict[str, str] = Field(default_factory=dict)

    def describe(self) -> dict[str, Any]:
        return {
            "cpus": {"max": self.max_cpus, "source": self.sources.get("cpus", "unknown")},
            "memory_mib": {
                "max": self.max_memory_mib,
                "source": self.sources.get("memory_mib", "unknown"),
            },
            "timeout_s": {
                "max": self.max_timeout_s,
                "source": self.sources.get("timeout_s", "unknown"),
            },
        }


class ClampEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    requested: int
    approved: int
    source: str


class ResourceDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    requested: ResourceRequest
    approved: ResourceRequest
    limits: ResourceLimits
    clamped: dict[str, ClampEntry] = Field(default_factory=dict)

    @property
    def was_clamped(self) -> bool:
        return bool(self.clamped)


def decide_resources(
    requested: ResourceRequest,
    limits: ResourceLimits,
    *,
    accept_clamp: bool,
) -> ResourceDecision:
    """按上限裁剪或拒绝；拒绝时给出字段、最大值与来源（默认 422）。"""

    approved = ResourceRequest(
        cpus=min(requested.cpus, limits.max_cpus),
        memory_mib=min(requested.memory_mib, limits.max_memory_mib),
        timeout_s=min(requested.timeout_s, limits.max_timeout_s),
    )
    if approved == requested:
        return ResourceDecision(requested=requested, approved=approved, limits=limits)
    overrides = {
        name: ClampEntry(
            requested=getattr(requested, name),
            approved=getattr(approved, name),
            source=limits.sources.get(name, "unknown"),
        )
        for name in ("cpus", "memory_mib", "timeout_s")
        if getattr(approved, name) != getattr(requested, name)
    }
    if not accept_clamp:
        raise InvalidRequestError(
            "资源请求超出可用范围",
            limits=limits.describe(),
            requested=requested.model_dump(),
            over_limit=list(overrides),
        )
    return ResourceDecision(
        requested=requested, approved=approved, limits=limits, clamped=overrides
    )


class QuotaLimits(BaseModel):
    """某一层级的配额行；``None`` 表示该维度未配置（不构成限制）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_concurrent: int | None = Field(default=None, ge=1)
    max_cpus: int | None = Field(default=None, ge=1)
    max_memory_mib: int | None = Field(default=None, ge=512)


class QuotaSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    user: QuotaLimits = Field(default_factory=QuotaLimits)
    workspace: QuotaLimits = Field(default_factory=QuotaLimits)
    project: QuotaLimits = Field(default_factory=QuotaLimits)
    tenant: QuotaLimits = Field(default_factory=QuotaLimits)


class UsageCounters(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    concurrent: int = 0
    cpus: int = 0
    memory_mib: int = 0


class ResourceUsage(BaseModel):
    """当前**已登记租约**的占用；不是 Docker stats 的请求观测。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    user: UsageCounters = Field(default_factory=UsageCounters)
    workspace: UsageCounters = Field(default_factory=UsageCounters)
    project: UsageCounters = Field(default_factory=UsageCounters)
    tenant: UsageCounters = Field(default_factory=UsageCounters)
    host: UsageCounters = Field(default_factory=UsageCounters)


class JobRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    job_id: str
    scope: ResourceScope
    subject: str
    idempotency_key: str
    request_hash: str
    request: dict[str, Any]
    state: JobState
    outcome: JobOutcome | None = None
    reason: str = ""
    priority: int = 0
    requested: ResourceRequest
    approved: ResourceRequest
    clamped: dict[str, ClampEntry] = Field(default_factory=dict)
    base_run_id: str | None = None
    attempt: int = Field(default=1, ge=1)
    fencing_token: int = Field(default=0, ge=0)
    worker_id: str | None = None
    host_id: str | None = None
    queued_at: datetime
    deadline_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def queued_seconds(self) -> int:
        reference = self.started_at or datetime.now(UTC)
        return max(0, int((reference - self.queued_at).total_seconds()))


class AttemptRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    attempt_id: str
    job_id: str
    attempt: int = Field(ge=1)
    fencing_token: int = Field(ge=0)
    worker_id: str
    host_id: str
    state: JobState
    outcome: JobOutcome | None = None
    reason: str = ""
    started_at: datetime
    finished_at: datetime | None = None


class LeaseRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    lease_id: str
    job_id: str
    attempt: int = Field(ge=1)
    fencing_token: int = Field(ge=0)
    scope_key: str
    tenant: str
    project: str | None = None
    workspace: str | None = None
    subject: str
    host_id: str
    cpus: int = Field(ge=1)
    memory_mib: int = Field(ge=512)
    acquired_at: datetime
    released_at: datetime | None = None
    released_by: str = ""


class WorkerRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    worker_id: str
    host_id: str
    state: WorkerState
    capacity_cpus: int = Field(ge=1)
    capacity_memory_mib: int = Field(ge=512)
    started_at: datetime
    heartbeat_at: datetime
    expires_at: datetime
    last_job_id: str | None = None

    def lost(self, now: datetime) -> bool:
        return self.state is WorkerState.ACTIVE and self.expires_at <= now


class ClaimResult(BaseModel):
    """领取结果：作业、尝试与资源租约在同一事务里登记。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    job: JobRecord
    attempt: AttemptRecord
    lease: LeaseRecord
    worker: WorkerRecord


class SubmitResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    job: JobRecord
    created: bool
    clamped: dict[str, ClampEntry] = Field(default_factory=dict)


class CancelResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    job: JobRecord
    canceled: bool
    detail: str = ""


class SchedulerLease(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    lease_name: str
    holder: str
    fencing_token: int
    acquired_at: datetime
    expires_at: datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def naive(value: datetime) -> datetime:
    """平台库统一存 UTC naive（与 A 批一致）。"""

    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def canonical_hash(payload: dict[str, Any], resources: ResourceRequest) -> str:
    """幂等键的请求指纹：只覆盖调度相关字段，不含凭据与日志。"""

    body = json.dumps(
        {"payload": payload, "resources": resources.model_dump()},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    if len(body.encode("utf-8")) > MAX_REQUEST_JSON:
        raise InvalidRequestError("调度请求负载超出上限", limit=MAX_REQUEST_JSON)
    return "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()


__all__ = [
    "ACTIVE_STATES",
    "AGING_INTERVAL_S",
    "AttemptRecord",
    "CancelResult",
    "ClaimResult",
    "ClampEntry",
    "DEFAULT_QUEUE_DEADLINE_S",
    "EXECUTION_TIMEOUT_REASON",
    "HARD_RESOURCE_LIMITS",
    "IDEMPOTENCY_PATTERN",
    "JOB_ID_PATTERN",
    "JobOutcome",
    "JobRecord",
    "JobState",
    "LARGE_CPUS",
    "LARGE_MEMORY_MIB",
    "LeaseRecord",
    "MAX_REQUEST_JSON",
    "PRESETS",
    "QUEUE_REASON_DEADLINE",
    "QuotaLimits",
    "QuotaSnapshot",
    "RESERVE_AFTER_S",
    "ResourceDecision",
    "ResourceLimits",
    "ResourcePreset",
    "ResourceRequest",
    "ResourceUsage",
    "SchedulerLease",
    "SubmitResult",
    "UsageCounters",
    "WORKER_ID_PATTERN",
    "WorkerRecord",
    "WorkerState",
    "aware",
    "canonical_hash",
    "decide_resources",
    "is_large",
    "naive",
    "utcnow",
]
