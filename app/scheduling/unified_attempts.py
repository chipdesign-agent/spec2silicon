"""统一 Attempt 的持久状态、失约收口和重试；成功只能由取证发布事务处理。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.design.ledger import RevisionLedgerStore
from app.errors import ArtifactIntegrityError, ConflictError, ResourceNotFoundError
from app.events.store import EventStore
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import (
    ACTIVE_STATES,
    AttemptRecord,
    ClaimResult,
    JobOutcome,
    JobRecord,
    JobState,
    aware,
)
from app.scheduling.queue import JobQueue
from app.scheduling.stage_scheduler import read_workflow
from app.scheduling.unified_sessions import WorkerSession, WorkerSessionStore
from app.security.scope import ResourceScope
from app.tools.eda.tool_trace import ObservedToolCall
from app.workflow.unified.evidence import StagePublication, read_current_publications
from app.workflow.unified.models import LogicalRun, RunState, StageKind, StageState
from app.workflow.unified.outbox import intent_for, persist_pending
from app.workflow.unified.runs import _run
from app.workflow.unified.state import StageDecision, advance, reopen_after_retry

_STAGE_OUTCOME = {
    JobOutcome.PASSED: StageState.PASSED,
    JobOutcome.FAILED: StageState.FAILED, JobOutcome.OOM: StageState.FAILED,
    JobOutcome.BLOCKED: StageState.BLOCKED, JobOutcome.INTERRUPTED: StageState.BLOCKED,
    JobOutcome.TIMEOUT: StageState.TIMEOUT, JobOutcome.CANCELED: StageState.CANCELED,
}
_RUNNING = {RunState.QUEUED, RunState.RUNNING, RunState.CANCELING}


def has_unreleased_leases(db: PlatformDatabase, conn: Any, run: LogicalRun) -> bool:
    row = db.fetch_one(
        conn, "SELECT l.lease_id FROM platform_resource_leases l "
        "JOIN platform_unified_stage_jobs s ON s.job_id=l.job_id "
        "WHERE s.run_id=%s AND l.scope_key=%s AND l.released_at IS NULL LIMIT 1", (run.run_id, run.scope.scope_key),
    )
    return row is not None


@dataclass(frozen=True)
class RecordedToolCall:
    ordinal: int
    container_execution_id: str
    image_id: str
    trace_sha256: str
    call: ObservedToolCall


class UnifiedAttemptStore:
    def __init__(self, database: PlatformDatabase, *, sessions: WorkerSessionStore) -> None:
        RevisionLedgerStore(database)
        self._db = database
        self._events = EventStore(database)
        self._sessions = sessions

    def job_history(self, *, run: LogicalRun, job_id: str) -> tuple[JobRecord, tuple[AttemptRecord, ...]]:
        """只列出关联到该 Run 的真实 Attempt；排队而未领取时返回空。"""
        with self._db.connection() as conn:
            link = self._db.fetch_one(
                conn, "SELECT stage_id FROM platform_unified_stage_jobs WHERE run_id=%s AND job_id=%s",
                (run.run_id, job_id),
            )
            if link is None:
                raise ResourceNotFoundError("统一阶段 Job 不存在")
            rows = self._db.fetch_all(
                conn, "SELECT a.* FROM platform_attempts a JOIN platform_unified_attempt_leases l "
                "ON l.attempt_id=a.attempt_id AND l.job_id=a.job_id AND l.fencing_token=a.fencing_token "
                "WHERE l.scope_key=%s AND l.run_id=%s AND a.job_id=%s ORDER BY a.attempt",
                (run.scope.scope_key, run.run_id, job_id),
            )
        job = JobQueue(self._db).get(job_id, scope=run.scope)
        if job is None or job.scope != run.scope:
            raise ResourceNotFoundError("统一阶段 Job 不存在")
        return job, tuple(AttemptRecord.model_validate(dict(
            row, started_at=aware(row["started_at"]),
            finished_at=None if row["finished_at"] is None else aware(row["finished_at"]),
        )) for row in rows)

    def recorded_calls(self, *, run: LogicalRun, job_id: str, attempt_id: str) -> tuple[RecordedToolCall, ...]:
        _, attempts = self.job_history(run=run, job_id=job_id)
        if not any(attempt.attempt_id == attempt_id for attempt in attempts):
            raise ResourceNotFoundError("统一阶段 Attempt 不存在")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT t.ordinal,t.container_execution_id,t.image_id,t.trace_sha256,t.command_key,t.call_json "
                "FROM platform_unified_tool_executions t JOIN platform_unified_stage_publications p "
                "ON p.attempt_id=t.attempt_id AND p.scope_key=t.scope_key AND p.run_id=t.run_id AND p.job_id=t.job_id "
                "AND p.fencing_token=t.fencing_token AND p.session_id=t.session_id "
                "AND p.container_execution_id=t.container_execution_id "
                "WHERE t.scope_key=%s AND t.run_id=%s AND t.job_id=%s AND t.attempt_id=%s ORDER BY t.ordinal",
                (run.scope.scope_key, run.run_id, job_id, attempt_id),
            )
        calls = []
        for ordinal, row in enumerate(rows, 1):
            try:
                call = ObservedToolCall.model_validate_json(row["call_json"])
            except ValueError as exc:
                raise ArtifactIntegrityError("逐工具执行记录不可读") from exc
            if row["ordinal"] != ordinal or row["command_key"] != call.execution.command_key:
                raise ArtifactIntegrityError("逐工具执行记录与登记身份不一致")
            calls.append(RecordedToolCall(ordinal, row["container_execution_id"], row["image_id"],
                                          row["trace_sha256"], call))
        return tuple(calls)

    def _lock_run(self, conn: Any, scope: ResourceScope, run_id: str) -> LogicalRun:
        row = self._db.fetch_one(
            conn, "SELECT * FROM platform_unified_runs WHERE run_id=%s AND scope_key=%s FOR UPDATE",
            (run_id, scope.scope_key),
        )
        if row is None or (run := _run(row)).scope != scope:
            raise ResourceNotFoundError("统一 Run 不存在")
        return run

    def _lock_job(self, conn: Any, run: LogicalRun, job_id: str) -> dict[str, Any]:
        link = self._db.fetch_one(
            conn, "SELECT stage_id FROM platform_unified_stage_jobs WHERE run_id=%s AND job_id=%s",
            (run.run_id, job_id),
        )
        row = self._db.fetch_one(
            conn, "SELECT job_id,state,outcome,attempt,fencing_token,worker_id,host_id,"
            "deadline_at<=UTC_TIMESTAMP(6) AS queue_expired FROM platform_jobs "
            "WHERE job_id=%s AND scope_key=%s FOR UPDATE", (job_id, run.scope.scope_key),
        ) if link is not None else None
        if row is None or link is None:
            raise ResourceNotFoundError("统一阶段 Job 不存在")
        return dict(row, stage_id=link["stage_id"])

    def require_authority_in_transaction(
        self, conn: Any, *, session: WorkerSession, run_id: str, claim: ClaimResult,
    ) -> tuple[LogicalRun, dict[str, Any]]:
        """在 Runtime 执行/发布事务内用数据库时钟核对当前 Run、会话与 Attempt。"""
        self._sessions.require_live_in_transaction(conn, session)
        run = self._lock_run(conn, session.scope, run_id)
        if run.cancel_requested_at is not None or run.state is not RunState.RUNNING:
            raise ConflictError("Run 已撤销执行权限")
        job = self._lock_job(conn, run, claim.job.job_id)
        if (job["attempt"], job["fencing_token"], job["worker_id"], job["host_id"]) != (
            claim.attempt.attempt, claim.attempt.fencing_token, session.worker_id, session.host_id,
        ) or job["state"] not in ACTIVE_STATES or claim.job.scope != run.scope:
            raise ConflictError("Job 已不属于当前 Attempt")
        row = self._db.fetch_one(
            conn, "SELECT attempt_id FROM platform_unified_attempt_leases "
            "WHERE attempt_id=%s AND scope_key=%s AND run_id=%s AND job_id=%s AND session_id=%s "
            "AND fencing_token=%s AND revoked_at IS NULL AND expires_at>UTC_TIMESTAMP(6) "
            "AND deadline_at>UTC_TIMESTAMP(6) FOR UPDATE",
            (claim.attempt.attempt_id, run.scope.scope_key, run_id, claim.job.job_id,
             session.session_id, claim.attempt.fencing_token),
        )
        if row is None:
            raise ConflictError("Attempt Lease 已失效")
        return run, job

    def mark_running(self, *, session: WorkerSession, run_id: str, claim: ClaimResult) -> None:
        with self._db.transaction() as conn:
            run, job = self.require_authority_in_transaction(conn, session=session, run_id=run_id, claim=claim)
            if job["state"] != JobState.PREPARING:
                raise ConflictError("Attempt 未处于 PREPARING")
            self._db.execute(conn, "UPDATE platform_jobs SET state=%s WHERE job_id=%s",
                             (JobState.RUNNING, job["job_id"]))
            self._db.execute(conn, "UPDATE platform_attempts SET state=%s WHERE attempt_id=%s",
                             (JobState.RUNNING, claim.attempt.attempt_id))
            self._events.append(conn, scope=run.scope, run_id=run_id, job_id=job["job_id"], kind="job_running",
                                payload={"stage_id": job["stage_id"], "attempt_id": claim.attempt.attempt_id})

    def finish_failure(
        self, *, session: WorkerSession, run_id: str, claim: ClaimResult, outcome: JobOutcome, reason: str,
    ) -> LogicalRun:
        if outcome not in {JobOutcome.FAILED, JobOutcome.OOM, JobOutcome.BLOCKED}:
            raise ConflictError("此入口只收口当前 Attempt 的失败；不接受通过、超时或取消")
        with self._db.transaction() as conn:
            run, job = self.require_authority_in_transaction(conn, session=session, run_id=run_id, claim=claim)
            if self._unreleased(conn, run, job):
                raise ConflictError("尚未确认当前 Attempt 停止")
            self._close(conn, run, job, outcome, reason, claim.attempt.attempt_id)
            return self._advance(conn, run, changed_jobs=True)

    def finish_publication_in_transaction(
        self, conn: Any, run: LogicalRun, job: dict[str, Any], *, publication: StagePublication,
    ) -> LogicalRun:
        """调用方须持有当前发布权限、验证原生证据及所有暂存引用。"""
        attempt = publication.attempt
        if self._unreleased(conn, run, job):
            raise ConflictError("尚未确认本次取证容器已停止")
        self._db.execute(
            conn, "INSERT INTO platform_unified_stage_publications "
            "(attempt_id,scope_key,run_id,stage_id,job_id,fencing_token,session_id,snapshot_hash,"
            "container_execution_id,remote_execution_id,publication_json,published_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,UTC_TIMESTAMP(6))",
            (attempt.attempt_id, run.scope.scope_key, run.run_id, job["stage_id"], job["job_id"],
             attempt.fence, publication.session_id, run.snapshot_hash, publication.container_execution_id,
             publication.remote_execution_id,
             publication.model_dump_json()),
        )
        self._events.append(conn, scope=run.scope, run_id=run.run_id, job_id=job["job_id"], kind="stage_published",
                            payload={"stage_id": job["stage_id"], "attempt_id": attempt.attempt_id})
        if publication.kind is StageKind.SIMULATION:
            reason = "results_xml_verified" if publication.outcome == JobOutcome.PASSED else "simulation_failed"
        elif publication.kind is StageKind.LINT:
            reason = "lint_report_verified" if publication.outcome == JobOutcome.PASSED else "lint_failed"
        else:
            stage = publication.kind.value
            reason = f"native_{stage}_verified" if publication.outcome == JobOutcome.PASSED else f"{stage}_failed"
        self._close(conn, run, job, publication.outcome, reason, attempt.attempt_id)
        return self._advance(conn, run, changed_jobs=True)

    def reconcile_due(self, *, scope: ResourceScope, after_run_id: str = "") -> str:
        """按稳定游标检查过期／撤权任务，避免长期无法停止的作业饿死其他 Run。"""
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT r.run_id FROM platform_unified_runs r WHERE r.scope_key=%s AND r.run_id>%s "
                "AND (r.state='CANCELING' OR (r.state IN ('QUEUED','RUNNING') AND EXISTS ("
                "SELECT 1 FROM platform_unified_stage_jobs s JOIN platform_jobs j ON j.job_id=s.job_id "
                "LEFT JOIN platform_unified_attempt_leases a ON a.job_id=j.job_id AND a.fencing_token=j.fencing_token "
                "LEFT JOIN platform_unified_worker_sessions w ON w.scope_key=a.scope_key AND w.session_id=a.session_id "
                "WHERE s.run_id=r.run_id AND j.scope_key=r.scope_key "
                "AND ((j.state='QUEUED' AND j.deadline_at<=UTC_TIMESTAMP(6)) "
                "OR (j.state IN ('PREPARING','RUNNING','FINALIZING') "
                "AND (a.expires_at<=UTC_TIMESTAMP(6) OR a.deadline_at<=UTC_TIMESTAMP(6) OR w.session_id IS NULL "
                "OR w.expires_at<=UTC_TIMESTAMP(6))))))) ORDER BY r.run_id LIMIT 32",
                (scope.scope_key, after_run_id),
            )
        for row in rows:
            self.reconcile(scope=scope, run_id=row["run_id"])
        return rows[-1]["run_id"] if len(rows) == 32 else ""

    def reconcile(self, *, scope: ResourceScope, run_id: str) -> LogicalRun:
        """收口超时和失联 Attempt。只撤销发布资格；不会释放物理资源。"""
        with self._db.transaction() as conn:
            run = self._lock_run(conn, scope, run_id)
            if run.state not in _RUNNING:
                return run
            jobs = self._db.fetch_all(
                conn, "SELECT j.job_id FROM platform_jobs j "
                "JOIN platform_unified_stage_jobs s ON s.job_id=j.job_id "
                "WHERE s.run_id=%s AND j.scope_key=%s AND j.state<>%s ORDER BY s.stage_id",
                (run_id, scope.scope_key, JobState.FINISHED),
            )
            changed = False
            for row in jobs:
                job = self._lock_job(conn, run, row["job_id"])
                if job["state"] == JobState.QUEUED:
                    if job["queue_expired"]:
                        self._close(conn, run, job, JobOutcome.TIMEOUT, "queue_deadline", None)
                        changed = True
                elif job["state"] in ACTIVE_STATES:
                    changed |= self._reconcile_active(conn, run, job)
            return self._advance(conn, run, changed_jobs=changed)

    def _reconcile_active(self, conn: Any, run: LogicalRun, job: dict[str, Any]) -> bool:
        lease = self._db.fetch_one(
            conn, "SELECT attempt_id,session_id,revoked_at,expires_at<=UTC_TIMESTAMP(6) AS expired,"
            "deadline_at<=UTC_TIMESTAMP(6) AS timed_out FROM platform_unified_attempt_leases "
            "WHERE scope_key=%s AND run_id=%s AND job_id=%s AND fencing_token=%s FOR UPDATE",
            (run.scope.scope_key, run.run_id, job["job_id"], job["fencing_token"]),
        )
        if lease is None:
            raise ArtifactIntegrityError("活跃 Job 缺少 Attempt Lease")
        if run.cancel_requested_at is not None:
            outcome, reason = JobOutcome.CANCELED, "run_cancel_requested"
        elif lease["timed_out"]:
            outcome, reason = JobOutcome.TIMEOUT, "execution_timeout"
        elif lease["expired"] or self._db.fetch_one(
            conn, "SELECT session_id FROM platform_unified_worker_sessions "
            "WHERE scope_key=%s AND session_id=%s AND expires_at>UTC_TIMESTAMP(6)",
            (run.scope.scope_key, lease["session_id"]),
        ) is None:
            outcome, reason = JobOutcome.INTERRUPTED, "worker_lost"
        else:
            return False
        if lease["revoked_at"] is None:
            self._revoke(conn, lease["attempt_id"])
            self._events.append(conn, scope=run.scope, run_id=run.run_id, job_id=job["job_id"],
                                kind="recovery_attempt", payload={"attempt_id": lease["attempt_id"], "reason": reason})
        if outcome != JobOutcome.INTERRUPTED and self._unreleased(conn, run, job):
            return False
        self._close(conn, run, job, outcome, reason, lease["attempt_id"])
        return True

    def _unreleased(self, conn: Any, run: LogicalRun, job: dict[str, Any]) -> bool:
        lease = self._db.fetch_one(
            conn, "SELECT released_at FROM platform_resource_leases "
            "WHERE scope_key=%s AND job_id=%s AND fencing_token=%s FOR UPDATE",
            (run.scope.scope_key, job["job_id"], job["fencing_token"]),
        )
        if lease is None:
            raise ArtifactIntegrityError("活跃 Attempt 缺少物理资源租约")
        return lease["released_at"] is None

    def _revoke(self, conn: Any, attempt_id: str) -> None:
        self._db.execute(conn, "UPDATE platform_unified_attempt_leases SET revoked_at=UTC_TIMESTAMP(6) "
                         "WHERE attempt_id=%s AND revoked_at IS NULL", (attempt_id,))

    def _close(
        self, conn: Any, run: LogicalRun, job: dict[str, Any], outcome: JobOutcome, reason: str, attempt_id: str | None,
    ) -> None:
        reason = reason[:200]
        self._db.execute(conn, "UPDATE platform_jobs SET state=%s,outcome=%s,reason=%s,finished_at=UTC_TIMESTAMP(6) "
                         "WHERE job_id=%s", (JobState.FINISHED, outcome, reason, job["job_id"]))
        if attempt_id is not None:
            self._revoke(conn, attempt_id)
            if self._db.execute(
                conn, "UPDATE platform_attempts SET state=%s,outcome=%s,reason=%s,finished_at=UTC_TIMESTAMP(6) "
                "WHERE attempt_id=%s AND job_id=%s AND fencing_token=%s AND finished_at IS NULL",
                (JobState.FINISHED, outcome, reason, attempt_id, job["job_id"], job["fencing_token"]),
            ) != 1:
                raise ArtifactIntegrityError("活跃 Attempt 未能写入终态")
        self._db.execute(conn, "UPDATE platform_unified_stages SET state=%s,reason=%s WHERE run_id=%s AND stage_id=%s",
                         (_STAGE_OUTCOME[outcome], reason, run.run_id, job["stage_id"]))
        self._events.append(conn, scope=run.scope, run_id=run.run_id, job_id=job["job_id"], kind="job_finished",
                            payload={"stage_id": job["stage_id"], "outcome": outcome,
                                     "reason": reason, "attempt_id": attempt_id})

    def _stages(self, conn: Any, run: LogicalRun) -> dict[str, StageDecision]:
        rows = self._db.fetch_all(
            conn, "SELECT stage_id,state,reason FROM platform_unified_stages WHERE run_id=%s", (run.run_id,),
        )
        return {row["stage_id"]: StageDecision(StageState(row["state"]), row["reason"]) for row in rows}

    def _advance(self, conn: Any, run: LogicalRun, *, changed_jobs: bool) -> LogicalRun:
        prior = self._stages(conn, run)
        workflow = read_workflow(self._db, conn, run)
        passed = {key for key, stage in prior.items() if stage.state is StageState.PASSED}
        published = read_current_publications(self._db, conn, run) if passed else {}
        outputs = {key: frozenset(item.ref.name for item in published[key].outputs)
                   for key in passed if key in published}
        if outputs.keys() != passed or any(
            {port.name: port.artifact_type for port in stage.outputs}
            != {item.ref.name: item.artifact_type for item in published[stage.stage_id].outputs}
            for stage in workflow.stages if stage.stage_id in passed
        ):
            raise ArtifactIntegrityError("通过阶段缺少与固定 Workflow 一致的权威发布")
        decision = advance(workflow, prior, verified_outputs=outputs,
                           cancel_requested=run.cancel_requested_at is not None, manifest_published=False)
        state = decision.state
        if state is RunState.CANCELED and has_unreleased_leases(self._db, conn, run):
            state = RunState.CANCELING
        changed = changed_jobs or state != run.state
        for key, stage in decision.stages.items():
            if stage == prior[key]:
                continue
            changed = True
            self._db.execute(
                conn, "UPDATE platform_unified_stages SET state=%s,reason=%s WHERE run_id=%s AND stage_id=%s",
                (stage.state, stage.reason, run.run_id, key),
            )
            if stage.state is StageState.READY:
                persist_pending(self._db, conn, intent_for(run.scope, run.run_id, key))
        if changed:
            self._db.execute(
                conn, "UPDATE platform_unified_runs SET state=%s,finished_at=IF(%s,NULL,UTC_TIMESTAMP(6)),"
                "generation=generation+1 WHERE run_id=%s", (state, state in _RUNNING, run.run_id),
            )
            return self._lock_run(conn, run.scope, run.run_id)
        return run

    def retry(self, *, scope: ResourceScope, run_id: str, job_id: str) -> LogicalRun:
        """记录新一轮排队；保留旧 Attempt 和物理占用，由领取重新检查配额。"""
        with self._db.transaction() as conn:
            run = self._lock_run(conn, scope, run_id)
            job = self._lock_job(conn, run, job_id)
            if job["state"] != JobState.FINISHED or run.state in {RunState.PASSED, RunState.CANCELED}:
                raise ConflictError("Job 未进入可重试终态")
            if run.manifest is not None:
                previous = self._db.fetch_one(
                    conn, "SELECT state,ref_json FROM platform_unified_run_manifests "
                    "WHERE run_id=%s AND generation=%s AND scope_key=%s",
                    (run_id, run.generation, scope.scope_key),
                )
                if (previous is None or previous["state"] != run.state or run.manifest.version != run.generation
                        or previous["ref_json"] != run.manifest.model_dump_json()):
                    raise ArtifactIntegrityError("重试前无法确认当前终态 Manifest 已保留")
            workflow = read_workflow(self._db, conn, run)
            prior = self._stages(conn, run)
            retry = reopen_after_retry(workflow, prior, job["stage_id"], current_attempt=job["attempt"],
                                       cancel_requested=run.cancel_requested_at is not None)
            for key, stage in retry.items():
                if key == job["stage_id"]:
                    stage = StageDecision(StageState.QUEUED)
                if stage != prior[key]:
                    self._db.execute(
                        conn, "UPDATE platform_unified_stages SET state=%s,reason=%s WHERE run_id=%s AND stage_id=%s",
                        (stage.state, stage.reason, run_id, key),
                    )
            self._db.execute(
                conn, "UPDATE platform_jobs SET state=%s,outcome=NULL,reason='',attempt=attempt+1,"
                "deadline_at=UTC_TIMESTAMP(6) + INTERVAL GREATEST(1,TIMESTAMPDIFF(SECOND,queued_at,deadline_at)) "
                "SECOND,queued_at=UTC_TIMESTAMP(6),started_at=NULL,finished_at=NULL,worker_id=NULL,host_id=NULL "
                "WHERE job_id=%s",
                (JobState.QUEUED, job_id),
            )
            if run.manifest is not None:
                self._db.execute(conn, "UPDATE platform_unified_runs SET manifest_ref_json=NULL WHERE run_id=%s",
                                 (run_id,))
            self._events.append(conn, scope=scope, run_id=run_id, job_id=job_id, kind="job_queued",
                                payload={"stage_id": job["stage_id"], "retry": True, "attempt": job["attempt"] + 1,
                                         "previous_reason": prior[job["stage_id"]].reason})
            return self._advance(conn, run, changed_jobs=True)
