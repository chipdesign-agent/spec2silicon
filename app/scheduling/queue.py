"""MySQL 持久作业队列（B 批）：提交、领取、心跳、终态与恢复。

为什么不用内存队列：多 Worker 部署时领取必须跨进程互斥且能承受重启。这里全部
依赖 InnoDB 的**行锁 + 条件更新**：

* 领取在单事务内完成：锁 worker 租约 → 锁调度领导者 → 锁候选作业 → 按固定顺序
  锁配额行 → 校验占用 → 条件更新作业 + 登记 attempt/resource lease；
* ``fencing_token`` 每次领取 +1；终态写回必须带匹配的 token，迟到的旧 Worker
  一律被拒；
* 终态**不**自动释放资源租约：必须等 controller 确认容器与子进程停止
  （:meth:`ResourceLeaseStore.confirm_stopped`，C 批接入）；
* 幂等键以 ``(scope_key, subject, key)`` 唯一；同一键不同请求返回 409。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from typing import Any

import pymysql
from pymysql.connections import Connection

from app.design.binding import BindingStore, RunDesignBinding, build_binding
from app.design.service import RevisionSnapshot
from app.errors import (
    AccessDeniedError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.events.store import EventStore
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import (
    AGING_INTERVAL_S,
    DEFAULT_QUEUE_DEADLINE_S,
    IDEMPOTENCY_PATTERN,
    LARGE_CPUS,
    LARGE_MEMORY_MIB,
    QUEUE_REASON_DEADLINE,
    RESERVE_AFTER_S,
    AttemptRecord,
    CancelResult,
    ClaimResult,
    JobOutcome,
    JobRecord,
    JobState,
    LeaseRecord,
    QuotaLimits,
    QuotaSnapshot,
    ResourceRequest,
    ResourceUsage,
    SchedulerLease,
    SubmitResult,
    UsageCounters,
    WorkerRecord,
    aware,
    canonical_hash,
    decide_resources,
    naive,
    utcnow,
)
from app.scheduling.quota import (
    DEFAULT_HOST_CPUS,
    DEFAULT_HOST_MEMORY_MIB,
    QUOTA_PROJECT,
    QUOTA_TENANT,
    QUOTA_USER,
    QUOTA_WORKSPACE,
    QuotaStore,
    quota_key,
    quota_violations,
)
from app.scheduling.unified_sessions import WorkerSession, WorkerSessionStore
from app.security.scope import SUBJECT_PATTERN, ResourceScope

_MAX_CANDIDATES = 20
# 旧提交 API 的幂等键格式禁止 @；旧库不需要统一迁移即可识别队列分区。
_UNIFIED_KEY_PREFIX = "@unified:"
_UNIFIED_KEYS = _UNIFIED_KEY_PREFIX + "%"


def bound_request_hash(
    approved: dict[str, Any], *, revision_id: str, snapshot_hash: str, resources: ResourceRequest
) -> str:
    """幂等与执行前完整性共用；绑定 checksum 含 job_id，不能纳入幂等指纹。"""
    return canonical_hash(
        dict(approved, design_revision_id=revision_id, snapshot_hash=snapshot_hash), resources
    )


class _BindingWriteFailure(Exception):
    """从提交事务传出绑定落库失败。"""


class JobQueue:
    def __init__(
        self,
        database: PlatformDatabase,
        *,
        aging_s: int = AGING_INTERVAL_S,
        reserve_after_s: int = RESERVE_AFTER_S,
        queue_deadline_s: int = DEFAULT_QUEUE_DEADLINE_S,
    ) -> None:
        if aging_s < 60 or reserve_after_s < 60 or queue_deadline_s < 60:
            raise ConflictError("调度时间参数过小")
        self._db = database
        self._db.ensure_schema()
        self._quotas = QuotaStore(database)
        self._aging_s = aging_s
        self._reserve_after_s = reserve_after_s
        self._queue_deadline_s = queue_deadline_s

    # ------------------------------------------------------------------ 提交

    def submit(
        self,
        *,
        scope: ResourceScope,
        subject: str,
        idempotency_key: str,
        payload: dict[str, Any],
        resources: ResourceRequest,
        accept_clamp: bool = False,
        priority: int = 0,
        now: datetime | None = None,
        snapshot: RevisionSnapshot | None = None,
    ) -> SubmitResult:
        """静态校验 + 幂等登记；返回 ``created`` 表示是否新建。"""

        _check_scope(scope)
        _check_subject(subject)
        _check_idempotency(idempotency_key)
        if not isinstance(payload, dict):
            raise InvalidRequestError("调度请求必须是结构化对象")
        if not isinstance(priority, int) or not -100 <= priority <= 100:
            raise InvalidRequestError("priority 必须在 -100..100", priority=priority)

        moment = now or utcnow()
        limits = self._quotas.submission_limits(scope, subject)
        decision = decide_resources(resources, limits, accept_clamp=accept_clamp)
        job_id = uuid.uuid4().hex
        binding = None
        bindings = None
        if snapshot is not None:
            if snapshot.revision.scope.scope_key != scope.scope_key:
                raise ResourceNotFoundError("设计版本不在当前工作区")
            bindings = BindingStore(self._db)
            binding = build_binding(
                run_id=job_id, snapshot=snapshot, overrides=None, created_by=subject, created_at=moment
            )
            fingerprint = bound_request_hash(
                payload, revision_id=binding.design_revision_id, snapshot_hash=binding.snapshot_hash,
                resources=resources,
            )
            payload = dict(payload, design_binding=binding.reference().payload())
        else:
            fingerprint = canonical_hash(payload, resources)
        try:
            with self._db.transaction() as conn:
                self._insert_queued(
                    conn, job_id=job_id, scope=scope, subject=subject, key=idempotency_key, fingerprint=fingerprint,
                    payload=payload, requested=resources, approved=decision.approved, priority=priority, moment=moment,
                    clamped={name: entry.model_dump() for name, entry in decision.clamped.items()},
                )
                if binding is not None and bindings is not None:
                    try:
                        bindings.insert_in_transaction(conn, binding)
                    except pymysql.MySQLError as exc:
                        # 单独区分绑定写入失败；不会误判成幂等作业重放。
                        raise _BindingWriteFailure from exc
        except _BindingWriteFailure as exc:
            raise StorageBackendError("写入作业设计绑定失败", job_id=job_id) from exc
        except StorageBackendError:
            existing = self._by_idempotency(scope, subject, idempotency_key)
            if existing is None:
                raise
            if existing.request_hash != fingerprint:
                raise ConflictError(
                    "幂等键已被不同请求占用",
                    idempotency_key=idempotency_key,
                    existing_job=existing.job_id,
                ) from None
            return SubmitResult(job=existing, created=False, clamped=existing.clamped)
        record = self.get(job_id)
        if record is None:  # pragma: no cover - 刚插入
            raise StorageBackendError("作业写入后不可见", job_id=job_id)
        return SubmitResult(job=record, created=True, clamped=decision.clamped)

    def enqueue_unified(
        self, conn: Connection, *, binding: RunDesignBinding, payload: dict[str, Any],
        requested: ResourceRequest, approved: ResourceRequest, moment: datetime,
    ) -> None:
        """在编排事务内登记已批准作业及其专属绑定；不自行提交或重算批准资源。"""
        self._insert_queued(
            conn, job_id=binding.run_id, scope=binding.scope, subject=binding.created_by,
            key=_UNIFIED_KEY_PREFIX + binding.run_id,
            fingerprint=bound_request_hash(
                payload, revision_id=binding.design_revision_id, snapshot_hash=binding.snapshot_hash,
                resources=requested,
            ),
            payload=dict(payload, design_binding=binding.reference().payload()),
            requested=requested, approved=approved, priority=0, moment=moment, clamped={},
        )
        BindingStore(self._db).insert_in_transaction(conn, binding)

    def _insert_queued(
        self, conn: Connection, *, job_id: str, scope: ResourceScope, subject: str, key: str,
        fingerprint: str, payload: dict[str, Any], requested: ResourceRequest, approved: ResourceRequest,
        priority: int, moment: datetime, clamped: dict[str, Any],
    ) -> None:
        from app.persistence.project_retention import require_active

        require_active(self._db, conn, scope)
        request_json = json.dumps(
            {"payload": payload, "resources": requested.model_dump()},
            sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        )
        self._db.execute(
            conn,
            "INSERT INTO platform_jobs "
            "(job_id, scope_key, scope_level, tenant_id, project_id, workspace_id, "
            " owner_subject, subject, idempotency_key, request_hash, request_json, "
            " state, outcome, reason, priority, requested_cpus, requested_memory_mib, "
            " requested_timeout_s, approved_cpus, approved_memory_mib, approved_timeout_s, "
            " clamp_json, base_run_id, attempt, fencing_token, worker_id, host_id, queued_at, deadline_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, '', %s, "
            "        %s, %s, %s, %s, %s, %s, %s, NULL, 1, 0, NULL, NULL, %s, %s)",
            (job_id, scope.scope_key, scope.level.value, scope.tenant, scope.project, scope.workspace, scope.owner,
             subject, key, fingerprint, request_json, JobState.QUEUED.value, priority,
             *requested.as_tuple(), *approved.as_tuple(), json.dumps(clamped, sort_keys=True, separators=(",", ":")),
             naive(moment), naive(moment + timedelta(seconds=self._queue_deadline_s))),
        )

    # ------------------------------------------------------------------ 查询

    def get(self, job_id: str, *, scope: ResourceScope | None = None) -> JobRecord | None:
        sql = "SELECT * FROM platform_jobs WHERE job_id = %s"
        params: list[Any] = [job_id]
        if scope is not None:
            sql += " AND scope_key = %s"
            params.append(scope.scope_key)
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, params)
        return None if row is None else _job_record(row)

    def list_for_scope(self, scope: ResourceScope, *, limit: int = 50) -> tuple[JobRecord, ...]:
        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200", limit=limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_jobs WHERE scope_key = %s "
                " ORDER BY queued_at DESC LIMIT %s",
                (scope.scope_key, limit),
            )
        return tuple(_job_record(row) for row in rows)

    def jobs_for_worker(self, worker_id: str) -> tuple[JobRecord, ...]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_jobs WHERE worker_id = %s AND state <> %s "
                " AND idempotency_key NOT LIKE %s ORDER BY started_at",
                (worker_id, JobState.FINISHED.value, _UNIFIED_KEYS),
            )
        return tuple(_job_record(row) for row in rows)

    def _by_idempotency(
        self, scope: ResourceScope, subject: str, key: str
    ) -> JobRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_jobs "
                " WHERE scope_key = %s AND subject = %s AND idempotency_key = %s",
                (scope.scope_key, subject, key),
            )
        return None if row is None else _job_record(row)

    # ------------------------------------------------------------------ 取消

    def cancel(
        self,
        job_id: str,
        *,
        scope: ResourceScope,
        subject: str,
        allow_any: bool = False,
        now: datetime | None = None,
    ) -> CancelResult:
        """只取消仍排队的作业；运行中的取消交给 C 批的受管停止流程。"""

        job = self.get(job_id, scope=scope)
        if job is None or job.idempotency_key.startswith(_UNIFIED_KEY_PREFIX):
            raise ResourceNotFoundError("作业不存在", job_id=job_id)
        if not allow_any and job.subject != subject:
            raise AccessDeniedError("只能取消自己提交的作业")
        moment = now or utcnow()
        sql = (
            "UPDATE platform_jobs SET state=%s, outcome=%s, reason=%s, finished_at=%s "
            " WHERE job_id=%s AND scope_key=%s AND state=%s"
        )
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                sql,
                (
                    JobState.FINISHED.value,
                    JobOutcome.CANCELED.value,
                    "canceled_before_start",
                    naive(moment),
                    job_id,
                    scope.scope_key,
                    JobState.QUEUED.value,
                ),
            )
        current = self.get(job_id, scope=scope)
        if current is None:  # pragma: no cover
            raise ResourceNotFoundError("作业不存在", job_id=job_id)
        if changed == 1:
            return CancelResult(job=current, canceled=True, detail="canceled_before_start")
        return CancelResult(
            job=current,
            canceled=False,
            detail="作业已开始或已结束：运行中的停止需 controller 确认容器退出",
        )

    # ------------------------------------------------------------------ 领取

    def claim(
        self,
        *,
        worker: WorkerRecord,
        scheduler: SchedulerLease,
        now: datetime | None = None,
    ) -> ClaimResult | None:
        """单事务领取一个作业；没有可领取候选返回 ``None``（不是错误）。"""

        moment = now or utcnow()
        with self._db.transaction() as conn:
            self._verify_scheduler(conn, scheduler, moment)
            self._verify_worker(conn, worker, moment)
            tenant = self._pick_tenant(conn, moment)
            if tenant is None:
                return None
            self._lock_tenant(conn, tenant)
            candidates = self._candidate_ids(conn, tenant, moment)
            if not candidates:
                return None
            reserved = self._reserved_large(conn, tenant, moment)
            for job_id in candidates:
                row = self._job_row(conn, job_id)
                if row is None:  # pragma: no cover - 已锁住
                    continue
                approved = _approved_from_row(row)
                if reserved is not None and _smaller_than(approved, reserved):
                    # 大任务已等待足够久：为它保留后续释放出来的资源。
                    return None
                job = _job_record(row)
                if not self._fits(conn, job, approved, worker, moment):
                    continue
                claimed = self._do_claim(conn, row, worker, moment)
                if claimed is not None:
                    return claimed
        return None

    def claim_unified(
        self, *, worker: WorkerRecord, scheduler: SchedulerLease, session: WorkerSession, sessions: WorkerSessionStore,
        stage_kinds: tuple[str, ...] | None = None, max_job_seconds: int | None = None,
    ) -> ClaimResult | None:
        """只领取本会话作用域内的统一作业，并在同一事务登记 Attempt Lease。"""
        if (worker.worker_id, worker.host_id) != (session.worker_id, session.host_id):
            raise ConflictError("Worker 记录与统一会话身份不一致")
        events = EventStore(self._db)
        with self._db.transaction() as conn:
            clock = self._db.fetch_one(conn, "SELECT UTC_TIMESTAMP(6) AS moment", ())
            assert clock is not None
            moment = aware(clock["moment"])
            self._verify_scheduler(conn, scheduler, moment)
            self._verify_worker(conn, worker, moment)
            sessions.require_live_in_transaction(conn, session)
            self._lock_tenant(conn, session.scope.tenant)
            filters = ""
            values: list[str | int] = []
            if stage_kinds is not None:
                if not stage_kinds:
                    return None
                placeholders = ",".join("%s" for _ in stage_kinds)
                filters += ("AND EXISTS (SELECT 1 FROM platform_unified_stages st WHERE "
                            "st.run_id=l.run_id AND st.stage_id=l.stage_id "
                            f"AND st.stage_kind IN ({placeholders})) ")
                values.extend(stage_kinds)
            if max_job_seconds is not None:
                filters += "AND GREATEST(j.approved_timeout_s,j.requested_timeout_s)<=%s "
                values.append(max_job_seconds)
            records = self._db.fetch_all(
                conn, "SELECT j.job_id,l.run_id,l.stage_id FROM platform_jobs j "
                "JOIN platform_unified_stage_jobs l ON l.job_id=j.job_id "
                "JOIN platform_unified_runs r ON r.run_id=l.run_id AND r.scope_key=j.scope_key "
                "WHERE j.scope_key=%s AND j.idempotency_key LIKE %s AND j.state=%s AND j.deadline_at>UTC_TIMESTAMP(6) "
                "AND r.cancel_requested_at IS NULL AND r.state IN ('QUEUED','RUNNING') "
                f"{filters}"
                "ORDER BY (j.priority + FLOOR(GREATEST(TIMESTAMPDIFF(SECOND,j.queued_at,%s),0)/%s)) DESC,"
                "j.queued_at,j.job_id LIMIT %s",
                (session.scope.scope_key, _UNIFIED_KEYS, JobState.QUEUED, *values,
                 naive(moment), self._aging_s, _MAX_CANDIDATES),
            )
            reserved = self._reserved_large(conn, session.scope.tenant, moment, scope=session.scope)
            for entry in records:
                parent = self._db.fetch_one(
                    conn, "SELECT state,cancel_requested_at FROM platform_unified_runs "
                    "WHERE run_id=%s AND scope_key=%s FOR UPDATE", (entry["run_id"], session.scope.scope_key),
                )
                if (parent is None or parent["cancel_requested_at"] is not None
                        or parent["state"] not in ("QUEUED", "RUNNING")):
                    continue
                row = self._db.fetch_one(
                    conn, "SELECT * FROM platform_jobs WHERE job_id=%s AND scope_key=%s AND idempotency_key=%s "
                    "AND state=%s AND deadline_at>UTC_TIMESTAMP(6) FOR UPDATE",
                    (entry["job_id"], session.scope.scope_key, _UNIFIED_KEY_PREFIX + entry["job_id"], JobState.QUEUED),
                )
                if row is None:
                    continue
                approved = _approved_from_row(row)
                if reserved is not None and _smaller_than(approved, reserved):
                    return None
                job = _job_record(row)
                if job.scope != session.scope or job.base_run_id is not None:
                    raise ConflictError("统一作业作用域或来源身份不一致")
                if not self._fits(conn, job, approved, worker, moment):
                    continue
                claim = self._do_claim(conn, row, worker, moment)
                if claim is None:
                    continue
                sessions.grant_in_transaction(conn, session=session, run_id=entry["run_id"], claim=claim)
                changed = self._db.execute(
                    conn, "UPDATE platform_unified_stages SET state='RUNNING',reason=NULL "
                    "WHERE run_id=%s AND stage_id=%s AND state='QUEUED'", (entry["run_id"], entry["stage_id"]),
                )
                if changed != 1:
                    raise ConflictError("领取时统一阶段不再处于排队状态")
                self._db.execute(
                    conn, "UPDATE platform_unified_runs SET state='RUNNING',generation=generation+1 WHERE run_id=%s",
                    (entry["run_id"],),
                )
                events.append(conn, scope=session.scope, run_id=entry["run_id"], kind="job_claimed", job_id=job.job_id,
                              payload={"stage_id": entry["stage_id"], "attempt_id": claim.attempt.attempt_id},
                              now=moment)
                return claim
        return None

    def _verify_scheduler(
        self, conn: Connection, scheduler: SchedulerLease, now: datetime
    ) -> None:
        row = self._db.fetch_one(
            conn,
            "SELECT holder, fencing_token, expires_at FROM platform_scheduler_leases "
            " WHERE lease_name = %s FOR UPDATE",
            (scheduler.lease_name,),
        )
        if row is None:
            raise ConflictError("调度领导者租约不存在", holder=scheduler.holder)
        if int(row["fencing_token"]) != scheduler.fencing_token:
            raise ConflictError(
                "调度领导者 fencing 已过期，停止调度",
                expected=scheduler.fencing_token,
                actual=int(row["fencing_token"]),
            )
        if aware(row["expires_at"]) <= now:
            raise ConflictError("调度领导者租约已过期", holder=scheduler.holder)

    def _verify_worker(self, conn: Connection, worker: WorkerRecord, now: datetime) -> None:
        row = self._db.fetch_one(
            conn,
            "SELECT worker_id, host_id FROM platform_worker_leases "
            " WHERE worker_id = %s AND state = 'ACTIVE' AND expires_at > %s FOR UPDATE",
            (worker.worker_id, naive(now)),
        )
        if row is None:
            raise ConflictError("worker 租约缺失或已过期，拒绝领取", worker_id=worker.worker_id)
        if str(row["host_id"]) != worker.host_id:
            raise ConflictError(
                "worker 声明的 host 与租约不一致", worker=worker.worker_id, host=worker.host_id
            )

    def _pick_tenant(self, conn: Connection, now: datetime) -> str | None:
        row = self._db.fetch_one(
            conn,
            "SELECT j.tenant_id AS tenant_id, MIN(j.queued_at) AS oldest, r.last_served_at "
            "  FROM platform_jobs j "
            "  LEFT JOIN platform_tenant_rotation r ON r.tenant_id = j.tenant_id "
            " WHERE j.state = 'QUEUED' AND j.deadline_at > %s AND j.idempotency_key NOT LIKE %s "
            " GROUP BY j.tenant_id, r.last_served_at "
            " ORDER BY r.last_served_at IS NOT NULL, r.last_served_at, oldest, j.tenant_id "
            " LIMIT 1",
            (naive(now), _UNIFIED_KEYS),
        )
        return None if row is None else str(row["tenant_id"])

    def _lock_tenant(self, conn: Connection, tenant: str) -> None:
        """同一租户内领取串行化。

        配额行在未配置时不存在，``SELECT ... FOR UPDATE`` 不锁任何行，两个 worker
        就可能同时通过校验而超卖；这里用必然存在的租户行作为租户级互斥点。
        锁顺序固定为 租户行 → 作业行 → 配额行 → 宿主行，跨租户仍可并行。
        """

        self._db.fetch_one(
            conn,
            "SELECT tenant_id FROM platform_tenants WHERE tenant_id = %s FOR UPDATE",
            (tenant,),
        )

    def _candidate_ids(self, conn: Connection, tenant: str, now: datetime) -> list[str]:
        rows = self._db.fetch_all(
            conn,
            "SELECT job_id FROM platform_jobs "
            " WHERE state = 'QUEUED' AND tenant_id = %s AND deadline_at > %s AND idempotency_key NOT LIKE %s "
            " ORDER BY (priority + FLOOR(GREATEST(TIMESTAMPDIFF(SECOND, queued_at, %s), 0) / %s)) DESC, "
            "          queued_at, job_id "
            " LIMIT %s FOR UPDATE",
            (tenant, naive(now), _UNIFIED_KEYS, naive(now), self._aging_s, _MAX_CANDIDATES),
        )
        return [str(row["job_id"]) for row in rows]

    def _reserved_large(
        self, conn: Connection, tenant: str, now: datetime, *, scope: ResourceScope | None = None,
    ) -> ResourceRequest | None:
        partition = "idempotency_key NOT LIKE %s" if scope is None else "idempotency_key LIKE %s AND scope_key = %s"
        params = (_UNIFIED_KEYS,) if scope is None else (_UNIFIED_KEYS, scope.scope_key)
        row = self._db.fetch_one(
            conn,
            "SELECT approved_cpus, approved_memory_mib, approved_timeout_s "
            "  FROM platform_jobs "
            f" WHERE state = 'QUEUED' AND tenant_id = %s AND deadline_at > %s AND {partition} "
            "   AND (approved_cpus >= %s OR approved_memory_mib >= %s) "
            "   AND TIMESTAMPDIFF(SECOND, queued_at, %s) >= %s "
            " ORDER BY queued_at LIMIT 1",
            (
                tenant,
                naive(now),
                *params,
                LARGE_CPUS,
                LARGE_MEMORY_MIB,
                naive(now),
                self._reserve_after_s,
            ),
        )
        if row is None:
            return None
        return ResourceRequest(
            cpus=int(row["approved_cpus"]),
            memory_mib=int(row["approved_memory_mib"]),
            timeout_s=int(row["approved_timeout_s"]),
        )

    def _job_row(self, conn: Connection, job_id: str) -> dict[str, Any] | None:
        return self._db.fetch_one(
            conn, "SELECT * FROM platform_jobs WHERE job_id = %s", (job_id,)
        )

    def _fits(
        self,
        conn: Connection,
        job: JobRecord,
        approved: ResourceRequest,
        worker: WorkerRecord,
        now: datetime,
    ) -> bool:
        """实时校验：固定顺序锁配额行，再比对并发/CPU/内存与 host 余量。"""

        scope = job.scope
        keys = (
            quota_key(QUOTA_USER, job.subject),
            quota_key(QUOTA_WORKSPACE, scope.scope_key),
            quota_key(QUOTA_PROJECT, f"{scope.tenant}/{scope.project}"),
            quota_key(QUOTA_TENANT, scope.tenant),
        )
        for key in keys:
            self._db.fetch_one(
                conn,
                "SELECT quota_key FROM platform_quotas WHERE quota_key = %s FOR UPDATE",
                (key,),
            )
        quotas = QuotaSnapshot(
            user=_quota_limits(conn, self._db, QUOTA_USER, job.subject),
            workspace=_quota_limits(conn, self._db, QUOTA_WORKSPACE, scope.scope_key),
            project=_quota_limits(
                conn, self._db, QUOTA_PROJECT, f"{scope.tenant}/{scope.project}"
            ),
            tenant=_quota_limits(conn, self._db, QUOTA_TENANT, scope.tenant),
        )
        usage = ResourceUsage(
            user=_usage_counters(conn, self._db, "subject = %s", (job.subject,)),
            workspace=_usage_counters(conn, self._db, "scope_key = %s", (scope.scope_key,)),
            project=_usage_counters(
                conn, self._db, "tenant_id = %s AND project_id = %s",
                (scope.tenant, scope.project),
            ),
            tenant=_usage_counters(conn, self._db, "tenant_id = %s", (scope.tenant,)),
            host=_usage_counters(conn, self._db, "host_id = %s", (worker.host_id,)),
        )
        if quota_violations(quotas, usage, approved):
            return False
        # host 容量与配额行在同一事务内读取并加锁，避免两个 worker 同时领取时
        # 各自读到旧余量而超卖（未登记 host 时按保守默认值，不假装已探测）。
        host_cpus, host_memory = _host_capacity(conn, self._db, worker.host_id)
        if usage.host.cpus + approved.cpus > host_cpus:
            return False
        if usage.host.memory_mib + approved.memory_mib > host_memory:
            return False
        return (
            worker.capacity_cpus >= approved.cpus
            and worker.capacity_memory_mib >= approved.memory_mib
        )

    def _do_claim(
        self,
        conn: Connection,
        row: dict[str, Any],
        worker: WorkerRecord,
        now: datetime,
    ) -> ClaimResult | None:
        job_id = str(row["job_id"])
        fencing = int(row["fencing_token"]) + 1
        attempt_no = int(row["attempt"])
        changed = self._db.execute(
            conn,
            "UPDATE platform_jobs SET state=%s, worker_id=%s, host_id=%s, "
            "       fencing_token=%s, started_at=%s "
            " WHERE job_id=%s AND state=%s AND fencing_token=%s",
            (
                JobState.PREPARING.value,
                worker.worker_id,
                worker.host_id,
                fencing,
                naive(now),
                job_id,
                JobState.QUEUED.value,
                int(row["fencing_token"]),
            ),
        )
        if changed != 1:
            return None
        attempt_id = uuid.uuid4().hex
        lease_id = uuid.uuid4().hex
        self._db.execute(
            conn,
            "INSERT INTO platform_attempts "
            "(attempt_id, job_id, attempt, fencing_token, worker_id, host_id, state, outcome, "
            " reason, started_at, finished_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, '', %s, NULL)",
            (
                attempt_id,
                job_id,
                attempt_no,
                fencing,
                worker.worker_id,
                worker.host_id,
                JobState.PREPARING.value,
                naive(now),
            ),
        )
        approved = _approved_from_row(row)
        self._db.execute(
            conn,
            "INSERT INTO platform_resource_leases "
            "(lease_id, job_id, attempt, fencing_token, scope_key, tenant_id, project_id, "
            " workspace_id, owner_subject, subject, host_id, cpus, memory_mib, acquired_at, "
            " released_at, released_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL, '')",
            (
                lease_id,
                job_id,
                attempt_no,
                fencing,
                str(row["scope_key"]),
                str(row["tenant_id"]),
                row["project_id"],
                row["workspace_id"],
                row["owner_subject"],
                str(row["subject"]),
                worker.host_id,
                approved.cpus,
                approved.memory_mib,
                naive(now),
            ),
        )
        self._db.execute(
            conn,
            "INSERT INTO platform_tenant_rotation (tenant_id, last_served_at) "
            "VALUES (%s, %s) ON DUPLICATE KEY UPDATE last_served_at=VALUES(last_served_at)",
            (str(row["tenant_id"]), naive(now)),
        )
        self._db.execute(
            conn,
            "UPDATE platform_worker_leases SET last_job_id=%s WHERE worker_id=%s",
            (job_id, worker.worker_id),
        )
        updated = self._job_row(conn, job_id)
        if updated is None:  # pragma: no cover
            return None
        return ClaimResult(
            job=_job_record(updated),
            attempt=AttemptRecord(
                attempt_id=attempt_id,
                job_id=job_id,
                attempt=attempt_no,
                fencing_token=fencing,
                worker_id=worker.worker_id,
                host_id=worker.host_id,
                state=JobState.PREPARING,
                started_at=now,
            ),
            lease=LeaseRecord(
                lease_id=lease_id,
                job_id=job_id,
                attempt=attempt_no,
                fencing_token=fencing,
                scope_key=str(row["scope_key"]),
                tenant=str(row["tenant_id"]),
                project=None if row["project_id"] is None else str(row["project_id"]),
                workspace=None if row["workspace_id"] is None else str(row["workspace_id"]),
                subject=str(row["subject"]),
                host_id=worker.host_id,
                cpus=approved.cpus,
                memory_mib=approved.memory_mib,
                acquired_at=now,
            ),
            worker=worker,
        )

    # ------------------------------------------------------------------ 状态推进

    def mark_running(
        self,
        *,
        job_id: str,
        fencing_token: int,
        now: datetime | None = None,
    ) -> JobRecord:
        # started_at 在 claim 时已写入；这里只做 PREPARING -> RUNNING 的状态推进。
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_jobs SET state=%s "
                " WHERE job_id=%s AND fencing_token=%s AND state=%s AND idempotency_key NOT LIKE %s",
                (
                    JobState.RUNNING.value,
                    job_id,
                    fencing_token,
                    JobState.PREPARING.value,
                    _UNIFIED_KEYS,
                ),
            )
            if changed == 1:
                self._db.execute(
                    conn,
                    "UPDATE platform_attempts SET state=%s "
                    " WHERE job_id=%s AND fencing_token=%s AND state=%s",
                    (
                        JobState.RUNNING.value,
                        job_id,
                        fencing_token,
                        JobState.PREPARING.value,
                    ),
                )
            row = self._job_row(conn, job_id)
        if changed != 1:
            raise ConflictError("作业不在 PREPARING 或 fencing 已过期", job_id=job_id)
        if row is None:  # pragma: no cover
            raise ResourceNotFoundError("作业不存在", job_id=job_id)
        return _job_record(row)

    def finish(
        self,
        *,
        job_id: str,
        fencing_token: int,
        outcome: JobOutcome,
        reason: str = "",
        stop_confirmed_by: str | None = None,
        now: datetime | None = None,
    ) -> JobRecord:
        """写入终态；``stop_confirmed_by`` 才是释放资源租约的唯一入口。"""

        moment = now or utcnow()
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_jobs SET state=%s, outcome=%s, reason=%s, finished_at=%s "
                " WHERE job_id=%s AND fencing_token=%s AND state IN (%s, %s, %s) AND idempotency_key NOT LIKE %s",
                (
                    JobState.FINISHED.value,
                    outcome.value,
                    reason[:200],
                    naive(moment),
                    job_id,
                    fencing_token,
                    JobState.PREPARING.value,
                    JobState.RUNNING.value,
                    JobState.FINALIZING.value,
                    _UNIFIED_KEYS,
                ),
            )
            if changed != 1:
                raise ConflictError(
                    "作业已终态或 fencing 已过期，拒绝写回",
                    job_id=job_id,
                    fencing_token=fencing_token,
                )
            self._db.execute(
                conn,
                "UPDATE platform_attempts SET state=%s, outcome=%s, reason=%s, finished_at=%s "
                " WHERE job_id=%s AND fencing_token=%s AND finished_at IS NULL",
                (
                    JobState.FINISHED.value,
                    outcome.value,
                    reason[:200],
                    naive(moment),
                    job_id,
                    fencing_token,
                ),
            )
            if stop_confirmed_by:
                self._db.execute(
                    conn,
                    "UPDATE platform_resource_leases SET released_at=%s, released_by=%s "
                    " WHERE job_id=%s AND fencing_token=%s AND released_at IS NULL",
                    (naive(moment), stop_confirmed_by, job_id, fencing_token),
                )
            row = self._job_row(conn, job_id)
        if row is None:  # pragma: no cover
            raise ResourceNotFoundError("作业不存在", job_id=job_id)
        return _job_record(row)

    def interrupt(
        self,
        *,
        job_id: str,
        fencing_token: int,
        confirmed_by: str,
        reason: str = "worker_lost",
        now: datetime | None = None,
    ) -> bool:
        """Worker 失联且 controller 确认容器停止后的收口；返回是否处理成功。"""

        if not confirmed_by:
            raise ConflictError("中断必须标注停止确认者", job_id=job_id)
        moment = now or utcnow()
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_jobs SET state=%s, outcome=%s, reason=%s, finished_at=%s "
                " WHERE job_id=%s AND fencing_token=%s AND state <> %s AND idempotency_key NOT LIKE %s",
                (
                    JobState.FINISHED.value,
                    JobOutcome.INTERRUPTED.value,
                    reason[:200],
                    naive(moment),
                    job_id,
                    fencing_token,
                    JobState.FINISHED.value,
                    _UNIFIED_KEYS,
                ),
            )
            if changed != 1:
                return False
            self._db.execute(
                conn,
                "UPDATE platform_attempts SET state=%s, outcome=%s, reason=%s, finished_at=%s "
                " WHERE job_id=%s AND fencing_token=%s",
                (
                    JobState.FINISHED.value,
                    JobOutcome.INTERRUPTED.value,
                    reason[:200],
                    naive(moment),
                    job_id,
                    fencing_token,
                ),
            )
            self._db.execute(
                conn,
                "UPDATE platform_resource_leases SET released_at=%s, released_by=%s "
                " WHERE job_id=%s AND fencing_token=%s AND released_at IS NULL",
                (naive(moment), confirmed_by, job_id, fencing_token),
            )
        return True

    def expire_waiting(self, *, now: datetime | None = None) -> int:
        """排队超时：终态 TIMEOUT + ``queue_deadline``（与执行超时用 reason 区分）。"""

        moment = now or utcnow()
        with self._db.transaction() as conn:
            return self._db.execute(
                conn,
                "UPDATE platform_jobs SET state=%s, outcome=%s, reason=%s, finished_at=%s "
                " WHERE state=%s AND deadline_at <= %s AND idempotency_key NOT LIKE %s",
                (
                    JobState.FINISHED.value,
                    JobOutcome.TIMEOUT.value,
                    QUEUE_REASON_DEADLINE,
                    naive(moment),
                    JobState.QUEUED.value,
                    naive(moment),
                    _UNIFIED_KEYS,
                ),
            )


# --------------------------------------------------------------------------- 辅助


def _check_scope(scope: ResourceScope) -> None:
    if not scope.executable:
        raise InvalidRequestError("作业必须提交到工作区作用域")


def _check_subject(subject: str) -> None:
    if not SUBJECT_PATTERN.match(subject or ""):
        raise InvalidRequestError("提交主体必须是 user:/service: 形式", subject=subject)


def _check_idempotency(key: str) -> None:
    if not IDEMPOTENCY_PATTERN.match(key or ""):
        raise InvalidRequestError(
            "idempotency_key 必须是 1..128 位字母/数字/._:-", key=key
        )


def _approved_from_row(row: dict[str, Any]) -> ResourceRequest:
    return ResourceRequest(
        cpus=int(row["approved_cpus"]),
        memory_mib=int(row["approved_memory_mib"]),
        timeout_s=int(row["approved_timeout_s"]),
    )


def _smaller_than(candidate: ResourceRequest, reserved: ResourceRequest) -> bool:
    return (
        candidate.cpus < reserved.cpus
        and candidate.memory_mib < reserved.memory_mib
    )


def _quota_limits(
    conn: Connection, db: PlatformDatabase, kind: str, key: str
) -> QuotaLimits:
    row = db.fetch_one(
        conn,
        "SELECT max_concurrent, max_cpus, max_memory_mib FROM platform_quotas "
        " WHERE quota_key = %s",
        (quota_key(kind, key),),
    )
    if row is None:
        return QuotaLimits()
    return QuotaLimits(
        max_concurrent=int(row["max_concurrent"]) or None,
        max_cpus=int(row["max_cpus"]) or None,
        max_memory_mib=int(row["max_memory_mib"]) or None,
    )


def _usage_counters(
    conn: Connection, db: PlatformDatabase, where: str, params: tuple[Any, ...]
) -> UsageCounters:
    row = db.fetch_one(
        conn,
        "SELECT COUNT(*) AS concurrent, COALESCE(SUM(cpus), 0) AS cpus, "
        "       COALESCE(SUM(memory_mib), 0) AS memory_mib "
        "  FROM platform_resource_leases WHERE released_at IS NULL AND " + where,
        params,
    )
    if row is None:  # pragma: no cover - COUNT 聚合总有行
        return UsageCounters()
    return UsageCounters(
        concurrent=int(row["concurrent"]),
        cpus=int(row["cpus"]),
        memory_mib=int(row["memory_mib"]),
    )


def _host_capacity(
    conn: Connection, db: PlatformDatabase, host_id: str
) -> tuple[int, int]:
    """事务内读取宿主可用容量（已扣系统预留）；未登记时取保守默认值。"""

    row = db.fetch_one(
        conn,
        "SELECT capacity_cpus, capacity_memory_mib, reserved_cpus, reserved_memory_mib "
        "  FROM platform_hosts WHERE host_id = %s FOR UPDATE",
        (host_id,),
    )
    if row is None:
        return (DEFAULT_HOST_CPUS, DEFAULT_HOST_MEMORY_MIB)
    return (
        max(1, int(row["capacity_cpus"]) - int(row["reserved_cpus"])),
        max(512, int(row["capacity_memory_mib"]) - int(row["reserved_memory_mib"])),
    )


def _job_record(row: dict[str, Any]) -> JobRecord:
    request_body = json.loads(str(row["request_json"]))
    clamp_body = json.loads(str(row["clamp_json"]) or "{}")
    owner = row["owner_subject"]
    if not owner:
        # 工作区级作业必须有归属人；缺失说明数据被损坏，不能构造出“无主”作用域。
        raise StorageBackendError("作业缺少工作区归属人", job_id=str(row["job_id"]))
    scope = ResourceScope.workspace_scope(
        str(row["tenant_id"]),
        str(row["project_id"]),
        str(row["workspace_id"]),
        str(owner),
    )
    return JobRecord(
        job_id=str(row["job_id"]),
        scope=scope,
        subject=str(row["subject"]),
        idempotency_key=str(row["idempotency_key"]),
        request_hash=str(row["request_hash"]),
        request=dict(request_body.get("payload", {})),
        state=JobState(str(row["state"])),
        outcome=None if row["outcome"] is None else JobOutcome(str(row["outcome"])),
        reason=str(row["reason"]),
        priority=int(row["priority"]),
        requested=ResourceRequest(
            cpus=int(row["requested_cpus"]),
            memory_mib=int(row["requested_memory_mib"]),
            timeout_s=int(row["requested_timeout_s"]),
        ),
        approved=_approved_from_row(row),
        clamped=clamp_body,
        base_run_id=None if row["base_run_id"] is None else str(row["base_run_id"]),
        attempt=int(row["attempt"]),
        fencing_token=int(row["fencing_token"]),
        worker_id=None if row["worker_id"] is None else str(row["worker_id"]),
        host_id=None if row["host_id"] is None else str(row["host_id"]),
        queued_at=aware(row["queued_at"]),
        deadline_at=aware(row["deadline_at"]),
        started_at=None if row["started_at"] is None else aware(row["started_at"]),
        finished_at=None if row["finished_at"] is None else aware(row["finished_at"]),
    )


__all__ = ["JobQueue"]
