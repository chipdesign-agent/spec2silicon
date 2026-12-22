"""统一 Worker 的独立领取与心跳；容器运行和权威发布由已登记的 Runtime 提供。"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Protocol

from app.errors import ChipDesignError, ConfigurationError, ConflictError, DesignBindingInvalidError
from app.persistence.platform_db import PlatformDatabase
from app.sandbox.unified_recovery import UnifiedSandboxRecovery
from app.scheduling.leases import ResourceLeaseStore, SchedulerLeaseStore, WorkerLeaseStore
from app.scheduling.models import ClaimResult, JobOutcome, JobRecord, JobState
from app.scheduling.queue import JobQueue
from app.scheduling.stage_scheduler import StageScheduler, VerifiedStageInputs
from app.scheduling.unified_attempts import UnifiedAttemptStore
from app.scheduling.unified_sessions import WorkerSession, WorkerSessionStore
from app.scheduling.worker import ExecutionResult
from app.security.scope import ResourceScope
from app.workflow.unified.manifest import RunManifestStore

LOGGER = logging.getLogger(__name__)


class GuardedStageRuntime(Protocol):
    def __call__(
        self, claim: ClaimResult, inputs: VerifiedStageInputs, *,
        session: WorkerSession, ensure_current: Callable[[], None],
    ) -> ExecutionResult:
        """Runtime 在创建、启动、运行轮询和发布前验权；撤权后停止并返回控制器回执。"""
        ...


class UnifiedWorkerLoop:
    """每进程一个作用域及会话；只有注入明确的受管 Runtime 才可领取。"""

    def __init__(
        self, database: PlatformDatabase, *, scope: ResourceScope, worker_id: str, host_id: str,
        capacity_cpus: int, capacity_memory_mib: int, stages: StageScheduler, runtime: GuardedStageRuntime,
        heartbeat_seconds: float = 5, session_ttl_seconds: int = 30,
        recovery: UnifiedSandboxRecovery | None = None, manifests: RunManifestStore | None = None,
        stage_kinds: tuple[str, ...] | None = None, max_job_seconds: int | None = None,
    ) -> None:
        if runtime is None or not 0 < heartbeat_seconds <= session_ttl_seconds / 2:
            raise ConfigurationError("统一 Worker 必须有受管 Runtime，并在租期内心跳")
        self._db = database
        from app.security.execution_authorization import ExecutionAuthorizationGate
        self._execution_gate = ExecutionAuthorizationGate(database)
        self._scope = scope
        self._queue = JobQueue(database)
        self._stage_kinds = stage_kinds
        self._max_job_seconds = max_job_seconds
        self._stages = stages
        self._runtime = runtime
        self._sessions = WorkerSessionStore(database, ttl_seconds=session_ttl_seconds)
        self._attempts = UnifiedAttemptStore(database, sessions=self._sessions)
        self._resources = ResourceLeaseStore(database)
        self._schedulers = SchedulerLeaseStore(database)
        self._workers = WorkerLeaseStore(database)
        self._session = self._sessions.open(scope=scope, worker_id=worker_id, host_id=host_id)
        self._worker = self._workers.register(worker_id, host_id, capacity_cpus=capacity_cpus,
                                              capacity_memory_mib=capacity_memory_mib)
        self._heartbeat_seconds = heartbeat_seconds
        self._stop = threading.Event()
        self._run_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._reconcile_cursor = ""
        self._recovery = recovery
        self._manifests = manifests
        self._recovery_cursor = ""

    def start(self) -> None:
        if self._stop.is_set():
            raise ConflictError("不能重启已经停止的 Worker 会话")
        if self._thread is None:
            self._thread = threading.Thread(target=self._heartbeat, name="cda-unified-heartbeat", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        # 会话自然失效；不能按稳定 ID 关闭可能已被替换的进程代次或释放物理租约。
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self._heartbeat_seconds + 1)

    def retire_idle(self) -> None:
        """Retire a pool slot after its current dispatch has finished."""
        with self._run_lock:
            self.stop()
            self._sessions.release(self._session)

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def _heartbeat(self) -> None:
        while not self._stop.wait(self._heartbeat_seconds):
            try:
                self._sessions.renew(self._session)
                self._worker = self._workers.heartbeat(self._session.worker_id)
            except ChipDesignError:
                self._stop.set()
                LOGGER.warning("统一 Worker 心跳失败，停止新领取", exc_info=True)
                return

    def run_once(self) -> JobRecord | None:
        with self._run_lock:
            if self._stop.is_set():
                return None
            self.start()
            return self._claim_and_execute()

    def serve_forever(self, *, poll_s: float = 5, stop: threading.Event | None = None) -> None:
        """在独立作用域持续派发和领取；外部停止信号只在当前 Job 收口后生效。"""
        if not 0 < poll_s <= 60:
            raise ConfigurationError("统一 Worker 的轮询间隔超出范围")
        self.start()
        stopper = stop if stop is not None else self._stop
        while not stopper.is_set() and not self._stop.is_set():
            try:
                job = self.run_once()
            except ChipDesignError:
                LOGGER.warning("统一 Worker 调度轮次失败", exc_info=True)
                job = None
            if job is None:
                stopper.wait(poll_s)

    def _claim_and_execute(self) -> JobRecord | None:
        self._reconcile_cursor = self._attempts.reconcile_due(scope=self._scope, after_run_id=self._reconcile_cursor)
        if self._recovery is not None:
            recovered = self._recovery.scan(scope=self._scope, host_id=self._session.host_id,
                                            after=self._recovery_cursor)
            self._recovery_cursor = recovered.cursor
        self._stages.reconcile_pending(scope=self._scope)
        if self._manifests is not None:
            self._manifests.reconcile(scope=self._scope)
        holder = self._session.session_id
        scheduler = self._schedulers.acquire(holder)
        if scheduler is None:
            return None
        try:
            if self._stop.is_set():
                return None
            claim = self._queue.claim_unified(worker=self._worker, scheduler=scheduler,
                                              stage_kinds=self._stage_kinds, max_job_seconds=self._max_job_seconds,
                                              session=self._session, sessions=self._sessions)
        finally:
            # 领导权只覆盖领取。其他 Worker 不必等本次工具执行或会话过期。
            self._schedulers.release(holder)
        if claim is None:
            return None
        with self._db.connection() as conn:
            link = self._db.fetch_one(conn, "SELECT run_id FROM platform_unified_stage_jobs WHERE job_id=%s",
                                      (claim.job.job_id,))
        if link is None:
            raise ConflictError("已领取的统一 Job 缺少 Run 关联")
        run_id = link["run_id"]
        authority = dict(session=self._session, run_id=run_id, claim=claim)

        def ensure_current() -> None:
            if self._stop.is_set():
                raise ConflictError("Worker 不再有执行权限")
            self._execution_gate.check(run_id, self._scope)
            with self._db.transaction() as conn:
                self._attempts.require_authority_in_transaction(conn, **authority)

        try:
            ensure_current()
            verified = self._stages.prepare_inputs(run_id=run_id, job=claim.job)
            self._attempts.mark_running(**authority)
        except (ChipDesignError, OSError, ValueError) as exc:
            # 前置失败可证明尚未调用运行器。进入运行器后，即使异常也不能这样释放资源。
            result = ExecutionResult(outcome=JobOutcome.BLOCKED, reason=getattr(exc, "code", "preflight_failed"),
                                     stop_confirmed_by="unified_worker_preflight")
        else:
            result = self._runtime(claim, verified, session=self._session, ensure_current=ensure_current)
        if result.stop_confirmed_by:
            self._resources.confirm_stopped(claim.job.job_id, attempt=claim.attempt.attempt,
                                            fencing_token=claim.attempt.fencing_token,
                                            confirmed_by=result.stop_confirmed_by)
        job = self._queue.get(claim.job.job_id, scope=self._scope)
        failure_published = (result.outcome is JobOutcome.FAILED and job is not None
                             and job.state is JobState.FINISHED and job.outcome is result.outcome
                             and job.fencing_token == claim.attempt.fencing_token)
        if (result.outcome in {JobOutcome.FAILED, JobOutcome.OOM, JobOutcome.BLOCKED}
                and result.stop_confirmed_by and not failure_published):
            try:
                self._attempts.finish_failure(**authority, outcome=result.outcome, reason=result.reason)
            except ConflictError:
                self._attempts.reconcile(scope=self._scope, run_id=run_id)
        elif result.outcome in {JobOutcome.CANCELED, JobOutcome.TIMEOUT, JobOutcome.INTERRUPTED}:
            self._attempts.reconcile(scope=self._scope, run_id=run_id)
        job = self._queue.get(claim.job.job_id, scope=self._scope)
        if result.outcome is JobOutcome.PASSED and (
            job is None or job.state is not JobState.FINISHED or job.outcome is not JobOutcome.PASSED
            or job.fencing_token != claim.attempt.fencing_token
        ):
            raise DesignBindingInvalidError("Runtime 报告通过，但无当前 Attempt 的权威发布")
        if self._manifests is not None:
            self._manifests.finalize(scope=self._scope, run_id=run_id)
        return job
