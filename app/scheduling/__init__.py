"""企业持久调度（B 批）：队列、配额、租约与 Worker 循环。

对外只暴露稳定入口；内部表结构与锁顺序见 :mod:`app.scheduling.queue`。
"""

from app.scheduling.commands import JobCommand, JobCommandPolicy
from app.scheduling.leases import (
    HEARTBEAT_S,
    SCHEDULER_LEASE_NAME,
    SCHEDULER_LEASE_TTL_S,
    WORKER_LEASE_TTL_S,
    ResourceLeaseStore,
    SchedulerLeaseStore,
    WorkerLeaseStore,
)
from app.scheduling.models import (
    PRESETS,
    AttemptRecord,
    CancelResult,
    ClaimResult,
    ClampEntry,
    JobOutcome,
    JobRecord,
    JobState,
    LeaseRecord,
    QuotaLimits,
    QuotaSnapshot,
    ResourceLimits,
    ResourceRequest,
    ResourceUsage,
    SchedulerLease,
    SubmitResult,
    UsageCounters,
    WorkerRecord,
    WorkerState,
    decide_resources,
)
from app.scheduling.quota import QuotaStore, available_resources, quota_violations
from app.scheduling.queue import JobQueue
from app.scheduling.worker import ExecutionResult, JobExecutor, WorkerLoop

__all__ = [
    "HEARTBEAT_S",
    "PRESETS",
    "SCHEDULER_LEASE_NAME",
    "SCHEDULER_LEASE_TTL_S",
    "WORKER_LEASE_TTL_S",
    "AttemptRecord",
    "CancelResult",
    "ClaimResult",
    "ClampEntry",
    "ExecutionResult",
    "JobCommand",
    "JobCommandPolicy",
    "JobExecutor",
    "JobOutcome",
    "JobQueue",
    "JobRecord",
    "JobState",
    "LeaseRecord",
    "QuotaLimits",
    "QuotaSnapshot",
    "QuotaStore",
    "ResourceLeaseStore",
    "ResourceLimits",
    "ResourceRequest",
    "ResourceUsage",
    "SchedulerLease",
    "SchedulerLeaseStore",
    "SubmitResult",
    "UsageCounters",
    "WorkerLeaseStore",
    "WorkerLoop",
    "WorkerRecord",
    "WorkerState",
    "available_resources",
    "decide_resources",
    "quota_violations",
]
