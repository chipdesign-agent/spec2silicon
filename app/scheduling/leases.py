"""Worker 租约、调度领导者租约与资源回收确认（B 批）。

三条硬规则：

1. Worker 心跳 10s、租约 60s；租约过期只标记 ``LOST``，**不**直接释放配额。
2. 资源配额只有在 controller 确认旧容器与子进程已停止后，才能由
   :meth:`ResourceLeaseStore.confirm_stopped` 释放（C 批接真实 controller）。
3. 调度领导者用 MySQL 单行租约；fencing_token 单调递增，旧领导者写回被拒。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.errors import ConflictError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import (
    WORKER_ID_PATTERN,
    LeaseRecord,
    SchedulerLease,
    WorkerRecord,
    WorkerState,
    aware,
    naive,
)

HEARTBEAT_S = 10
WORKER_LEASE_TTL_S = 60
SCHEDULER_LEASE_NAME = "scheduler"
SCHEDULER_LEASE_TTL_S = 30


def _utcnow() -> datetime:
    return datetime.now(UTC)


class WorkerLeaseStore:
    def __init__(self, database: PlatformDatabase, *, ttl_s: int = WORKER_LEASE_TTL_S) -> None:
        if ttl_s < 2 * HEARTBEAT_S:
            raise ConflictError("Worker 租约必须至少覆盖两个心跳周期")
        self._db = database
        self._ttl_s = ttl_s
        self._db.ensure_schema()

    def register(
        self,
        worker_id: str,
        host_id: str,
        *,
        capacity_cpus: int,
        capacity_memory_mib: int,
        now: datetime | None = None,
    ) -> WorkerRecord:
        """注册或重启 worker；同名 worker 重新注册视为新进程（覆盖租约）。"""

        if not WORKER_ID_PATTERN.match(worker_id or ""):
            raise ConflictError("worker_id 非法", worker_id=worker_id)
        if not WORKER_ID_PATTERN.match(host_id or "") or len(host_id) > 64:
            raise ConflictError("host_id 非法", host_id=host_id)
        if capacity_cpus < 1 or capacity_memory_mib < 512:
            raise ConflictError(
                "worker 容量非法", cpus=capacity_cpus, memory_mib=capacity_memory_mib
            )
        moment = now or _utcnow()
        expires = moment + timedelta(seconds=self._ttl_s)
        sql = (
            "INSERT INTO platform_worker_leases "
            "(worker_id, host_id, state, capacity_cpus, capacity_memory_mib, "
            " started_at, heartbeat_at, expires_at, last_job_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NULL) "
            "ON DUPLICATE KEY UPDATE host_id=VALUES(host_id), state=VALUES(state), "
            "capacity_cpus=VALUES(capacity_cpus), capacity_memory_mib=VALUES(capacity_memory_mib), "
            "started_at=VALUES(started_at), heartbeat_at=VALUES(heartbeat_at), "
            "expires_at=VALUES(expires_at), last_job_id=NULL"
        )
        with self._db.transaction() as conn:
            self._db.execute(
                conn,
                sql,
                (
                    worker_id,
                    host_id,
                    WorkerState.ACTIVE.value,
                    capacity_cpus,
                    capacity_memory_mib,
                    naive(moment),
                    naive(moment),
                    naive(expires),
                ),
            )
        return WorkerRecord(
            worker_id=worker_id,
            host_id=host_id,
            state=WorkerState.ACTIVE,
            capacity_cpus=capacity_cpus,
            capacity_memory_mib=capacity_memory_mib,
            started_at=moment,
            heartbeat_at=moment,
            expires_at=expires,
        )

    def heartbeat(
        self,
        worker_id: str,
        *,
        job_id: str | None = None,
        now: datetime | None = None,
    ) -> WorkerRecord:
        moment = now or _utcnow()
        expires = moment + timedelta(seconds=self._ttl_s)
        sql = (
            "UPDATE platform_worker_leases SET heartbeat_at=%s, expires_at=%s, "
            "       last_job_id=COALESCE(%s, last_job_id) "
            " WHERE worker_id=%s AND state=%s"
        )
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                sql,
                (naive(moment), naive(expires), job_id, worker_id, WorkerState.ACTIVE.value),
            )
        if changed != 1:
            raise ConflictError("worker 租约不存在或不是 ACTIVE", worker_id=worker_id)
        record = self.get(worker_id)
        if record is None:  # pragma: no cover - 刚更新过
            raise ResourceNotFoundError("worker 租约不存在", worker_id=worker_id)
        return record

    def stop(self, worker_id: str, *, now: datetime | None = None) -> None:
        moment = now or _utcnow()
        with self._db.transaction() as conn:
            self._db.execute(
                conn,
                "UPDATE platform_worker_leases SET state=%s, expires_at=%s WHERE worker_id=%s",
                (WorkerState.STOPPED.value, naive(moment), worker_id),
            )

    def get(self, worker_id: str) -> WorkerRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_worker_leases WHERE worker_id = %s",
                (worker_id,),
            )
        return None if row is None else self._record(row)

    def active(self, *, now: datetime | None = None) -> tuple[WorkerRecord, ...]:
        moment = now or _utcnow()
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_worker_leases WHERE state = %s AND expires_at > %s "
                "ORDER BY worker_id",
                (WorkerState.ACTIVE.value, naive(moment)),
            )
        return tuple(self._record(row) for row in rows)

    def expire(self, *, now: datetime | None = None) -> tuple[str, ...]:
        """把过期 ACTIVE 标记为 LOST；**不**释放任何资源租约。"""

        moment = now or _utcnow()
        with self._db.transaction() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT worker_id FROM platform_worker_leases "
                " WHERE state = %s AND expires_at <= %s FOR UPDATE",
                (WorkerState.ACTIVE.value, naive(moment)),
            )
            lost = tuple(str(row["worker_id"]) for row in rows)
            if lost:
                placeholders = ", ".join(["%s"] * len(lost))
                self._db.execute(
                    conn,
                    f"UPDATE platform_worker_leases SET state=%s WHERE worker_id IN ({placeholders})",
                    (WorkerState.LOST.value, *lost),
                )
        return lost

    def _record(self, row: dict[str, object]) -> WorkerRecord:
        return WorkerRecord(
            worker_id=str(row["worker_id"]),
            host_id=str(row["host_id"]),
            state=WorkerState(str(row["state"])),
            capacity_cpus=int(row["capacity_cpus"]),  # type: ignore[arg-type]
            capacity_memory_mib=int(row["capacity_memory_mib"]),  # type: ignore[arg-type]
            started_at=aware(row["started_at"]),  # type: ignore[arg-type]
            heartbeat_at=aware(row["heartbeat_at"]),  # type: ignore[arg-type]
            expires_at=aware(row["expires_at"]),  # type: ignore[arg-type]
            last_job_id=None if row["last_job_id"] is None else str(row["last_job_id"]),
        )


class ResourceLeaseStore:
    """资源租约的查询与"确认停止后释放"。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def confirm_stopped(
        self,
        job_id: str,
        *,
        attempt: int,
        fencing_token: int,
        confirmed_by: str,
        now: datetime | None = None,
    ) -> bool:
        """controller 确认容器与子进程已停止后释放租约；fencing 不匹配即拒绝。"""

        if not confirmed_by:
            raise ConflictError("释放租约必须标注确认者", job_id=job_id)
        moment = now or _utcnow()
        sql = (
            "UPDATE platform_resource_leases SET released_at=%s, released_by=%s "
            " WHERE job_id=%s AND attempt=%s AND fencing_token=%s AND released_at IS NULL"
        )
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                sql,
                (naive(moment), confirmed_by, job_id, attempt, fencing_token),
            )
        return changed == 1

    def pending_for_worker(self, worker_id: str) -> tuple[LeaseRecord, ...]:
        """该 worker 名下尚未释放的租约（恢复流程据此要求 controller 确认）。"""

        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT l.* FROM platform_resource_leases l "
                "  JOIN platform_jobs j ON j.job_id = l.job_id "
                " WHERE j.worker_id = %s AND l.released_at IS NULL ORDER BY l.acquired_at",
                (worker_id,),
            )
        return tuple(self._record(row) for row in rows)

    def active_for_host(self, host_id: str) -> tuple[LeaseRecord, ...]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_resource_leases "
                " WHERE host_id = %s AND released_at IS NULL ORDER BY acquired_at",
                (host_id,),
            )
        return tuple(self._record(row) for row in rows)

    def _record(self, row: dict[str, object]) -> LeaseRecord:
        return LeaseRecord(
            lease_id=str(row["lease_id"]),
            job_id=str(row["job_id"]),
            attempt=int(row["attempt"]),  # type: ignore[arg-type]
            fencing_token=int(row["fencing_token"]),  # type: ignore[arg-type]
            scope_key=str(row["scope_key"]),
            tenant=str(row["tenant_id"]),
            project=None if row["project_id"] is None else str(row["project_id"]),
            workspace=None if row["workspace_id"] is None else str(row["workspace_id"]),
            subject=str(row["subject"]),
            host_id=str(row["host_id"]),
            cpus=int(row["cpus"]),  # type: ignore[arg-type]
            memory_mib=int(row["memory_mib"]),  # type: ignore[arg-type]
            acquired_at=aware(row["acquired_at"]),  # type: ignore[arg-type]
            released_at=None if row["released_at"] is None else aware(row["released_at"]),  # type: ignore[arg-type]
            released_by=str(row["released_by"]),
        )


class SchedulerLeaseStore:
    """单行领导者租约；只有持锁者可以驱动调度循环。"""

    def __init__(self, database: PlatformDatabase, *, ttl_s: int = SCHEDULER_LEASE_TTL_S) -> None:
        self._db = database
        self._ttl_s = ttl_s
        self._db.ensure_schema()

    def acquire(self, holder: str, *, now: datetime | None = None) -> SchedulerLease | None:
        moment = now or _utcnow()
        expires = moment + timedelta(seconds=self._ttl_s)
        with self._db.transaction() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT holder, fencing_token, acquired_at, expires_at "
                "  FROM platform_scheduler_leases WHERE lease_name = %s FOR UPDATE",
                (SCHEDULER_LEASE_NAME,),
            )
            if row is None:
                self._db.execute(
                    conn,
                    "INSERT INTO platform_scheduler_leases "
                    "(lease_name, holder, fencing_token, acquired_at, expires_at) "
                    "VALUES (%s, %s, 1, %s, %s)",
                    (SCHEDULER_LEASE_NAME, holder, naive(moment), naive(expires)),
                )
                return SchedulerLease(
                    lease_name=SCHEDULER_LEASE_NAME,
                    holder=holder,
                    fencing_token=1,
                    acquired_at=moment,
                    expires_at=expires,
                )
            current = SchedulerLease(
                lease_name=SCHEDULER_LEASE_NAME,
                holder=str(row["holder"]),
                fencing_token=int(row["fencing_token"]),  # type: ignore[arg-type]
                acquired_at=aware(row["acquired_at"]),  # type: ignore[arg-type]
                expires_at=aware(row["expires_at"]),  # type: ignore[arg-type]
            )
            if current.holder != holder and current.expires_at > moment:
                return None
            fencing = current.fencing_token + 1
            self._db.execute(
                conn,
                "UPDATE platform_scheduler_leases SET holder=%s, fencing_token=%s, "
                "       acquired_at=%s, expires_at=%s WHERE lease_name=%s",
                (holder, fencing, naive(moment), naive(expires), SCHEDULER_LEASE_NAME),
            )
        return SchedulerLease(
            lease_name=SCHEDULER_LEASE_NAME,
            holder=holder,
            fencing_token=fencing,
            acquired_at=moment,
            expires_at=expires,
        )

    def release(self, holder: str, *, now: datetime | None = None) -> None:
        moment = now or _utcnow()
        with self._db.transaction() as conn:
            self._db.execute(
                conn,
                "UPDATE platform_scheduler_leases SET expires_at=%s "
                " WHERE lease_name=%s AND holder=%s",
                (naive(moment), SCHEDULER_LEASE_NAME, holder),
            )


__all__ = [
    "HEARTBEAT_S",
    "ResourceLeaseStore",
    "SCHEDULER_LEASE_NAME",
    "SCHEDULER_LEASE_TTL_S",
    "SchedulerLeaseStore",
    "WORKER_LEASE_TTL_S",
    "WorkerLeaseStore",
]
