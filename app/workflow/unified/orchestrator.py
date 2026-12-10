"""逻辑 Run 的事务编排；不把取消请求当成容器已经停止。"""

from __future__ import annotations

from app.design.ledger import RevisionLedgerStore
from app.errors import ArtifactIntegrityError, ResourceNotFoundError
from app.events.store import EventStore
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import JobOutcome, JobState
from app.scheduling.unified_attempts import has_unreleased_leases
from app.security.scope import ResourceScope
from app.verification.patch_store import PatchStore
from app.workflow.unified.models import LogicalRun, RunState, StageState
from app.workflow.unified.outbox import DispatchState
from app.workflow.unified.runs import _run
from app.workflow.unified.state import TERMINAL_STAGES

_ACTIVE_RUNS = {RunState.QUEUED, RunState.RUNNING, RunState.CANCELING}


class Orchestrator:
    def __init__(self, database: PlatformDatabase) -> None:
        RevisionLedgerStore(database)
        self._db = database
        self._events = EventStore(database)
        self._repairs = PatchStore(database)

    def request_cancellation(self, *, scope: ResourceScope, run_id: str) -> LogicalRun:
        """持久化已授权的取消请求，抑制尚未派发的阶段；有 Job 就等待确认。"""
        self._repairs.cancel_run(scope=scope, run_id=run_id)
        with self._db.transaction() as conn:
            run = self._db.fetch_one(
                conn, "SELECT * FROM platform_unified_runs WHERE run_id=%s AND scope_key=%s FOR UPDATE",
                (run_id, scope.scope_key),
            )
            if run is None or _run(run).scope != scope:
                raise ResourceNotFoundError("逻辑 Run 不存在")
            if RunState(run["state"]) not in _ACTIVE_RUNS or run["cancel_requested_at"] is not None:
                return _run(run)
            stages = self._db.fetch_all(
                conn, "SELECT s.stage_id,s.state,j.job_id FROM platform_unified_stages s "
                "LEFT JOIN platform_unified_stage_jobs j ON j.run_id=s.run_id AND j.stage_id=s.stage_id "
                "WHERE s.run_id=%s ORDER BY s.position",
                (run_id,),
            )
            if not stages:
                raise ArtifactIntegrityError("逻辑 Run 缺少持久阶段")
            waiting_for_stop = False
            for stage in stages:
                previous = StageState(stage["state"])
                if previous in TERMINAL_STAGES:
                    continue
                if stage["job_id"] is None:
                    if previous not in {StageState.WAITING, StageState.READY}:
                        raise ArtifactIntegrityError("活跃阶段缺少已派发 Job")
                    state = StageState.CANCELED
                else:
                    state = self._cancel_job(conn, scope=scope, run_id=run_id, job_id=stage["job_id"],
                                             stage_id=stage["stage_id"])
                    waiting_for_stop |= state is StageState.CANCELING
                self._db.execute(
                    conn, "UPDATE platform_unified_stages SET state=%s,reason=%s WHERE run_id=%s AND stage_id=%s",
                    (state, "run_cancel_requested", run_id, stage["stage_id"]),
                )
            self._db.execute(
                conn, "UPDATE platform_unified_dispatch SET state=%s WHERE run_id=%s AND scope_key=%s AND state=%s",
                (DispatchState.SUPPRESSED, run_id, scope.scope_key, DispatchState.PENDING),
            )
            waiting_for_stop |= has_unreleased_leases(self._db, conn, _run(run))
            state = RunState.CANCELING if waiting_for_stop else RunState.CANCELED
            self._db.execute(
                conn, "UPDATE platform_unified_runs SET state=%s,cancel_requested_at=UTC_TIMESTAMP(6),"
                "finished_at=IF(%s, NULL, UTC_TIMESTAMP(6)),generation=generation+1 WHERE run_id=%s AND scope_key=%s",
                (state, waiting_for_stop, run_id, scope.scope_key),
            )
            result = self._db.fetch_one(
                conn, "SELECT * FROM platform_unified_runs WHERE run_id=%s AND scope_key=%s", (run_id, scope.scope_key),
            )
            if result is None:
                raise ArtifactIntegrityError("取消后的逻辑 Run 不可读")
            return _run(result)

    def _cancel_job(self, conn, *, scope: ResourceScope, run_id: str, job_id: str, stage_id: str) -> StageState:
        row = self._db.fetch_one(
            conn, "SELECT state,outcome FROM platform_jobs WHERE job_id=%s AND scope_key=%s FOR UPDATE",
            (job_id, scope.scope_key),
        )
        if row is None:
            raise ArtifactIntegrityError("取消阶段时未找到同工作区 Job")
        if row["state"] == JobState.FINISHED and row["outcome"] == JobOutcome.CANCELED:
            return StageState.CANCELED
        if row["state"] != JobState.QUEUED:
            return StageState.CANCELING
        self._db.execute(
            conn, "UPDATE platform_jobs SET state=%s,outcome=%s,reason='canceled_before_start',"
            "finished_at=UTC_TIMESTAMP(6) WHERE job_id=%s AND scope_key=%s AND state=%s",
            (JobState.FINISHED, JobOutcome.CANCELED, job_id, scope.scope_key, JobState.QUEUED),
        )
        self._events.append(conn, scope=scope, run_id=run_id, job_id=job_id, kind="job_finished",
                            payload={"stage_id": stage_id, "outcome": JobOutcome.CANCELED,
                                     "reason": "canceled_before_start"})
        return StageState.CANCELED
