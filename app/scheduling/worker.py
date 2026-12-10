"""独立 Worker 循环（B 批）：注册租约 → 心跳 → 领取 → 执行 → 收口。

刻意的边界：

* **不**在这里实现容器生命周期。执行器由 C 批的受管 controller 注入；没有注入时
  :meth:`WorkerLoop.run_once` 直接抛 :class:`ConfigurationError`，绝不回落到
  ``isolation: none`` 静默执行。
* 终态写回**不**自动释放资源租约。执行器必须给出停止确认者
  （``ExecutionResult.stop_confirmed_by``），否则租约保留到 controller 确认，
  宁可少调度也不超卖。
* 心跳失败（租约被抢占或过期）后不再领取新作业；已领取作业的终态写回会被
  fencing 校验拒绝。
"""

from __future__ import annotations

import logging
import threading
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from app.errors import ChipDesignError, ConfigurationError
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.leases import (
    HEARTBEAT_S,
    SCHEDULER_LEASE_TTL_S,
    WORKER_LEASE_TTL_S,
    ResourceLeaseStore,
    SchedulerLeaseStore,
    WorkerLeaseStore,
)
from app.scheduling.models import (
    ClaimResult,
    JobOutcome,
    JobRecord,
    WorkerRecord,
)
from app.scheduling.queue import JobQueue

LOGGER = logging.getLogger(__name__)

#: 空闲时轮询间隔；领取本身由数据库阻塞（租户行锁），这里只是退避。
DEFAULT_POLL_S = 5.0


class ExecutionResult(BaseModel):
    """执行器对一次领取的收口结论。

    ``stop_confirmed_by`` 由 controller 在确认停止后写入，或由 Worker 在确认尚未创建容器的
    前置检查拒绝路径写入。为空表示"尚未确认停止"，资源租约继续保留。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    outcome: JobOutcome
    reason: str = ""
    stop_confirmed_by: str | None = None


class JobExecutor(Protocol):
    """受管执行器：消费一次 :class:`ClaimResult` 并返回收口结论。"""

    def __call__(self, claim: ClaimResult) -> ExecutionResult: ...


class WorkerLoop:
    """一个 Worker 进程的调度循环；同一时刻只领取并执行一个作业。"""

    def __init__(
        self,
        database: PlatformDatabase,
        *,
        worker_id: str,
        host_id: str,
        capacity_cpus: int,
        capacity_memory_mib: int,
        executor: JobExecutor | None = None,
        heartbeat_s: int = HEARTBEAT_S,
        worker_ttl_s: int = WORKER_LEASE_TTL_S,
        scheduler_ttl_s: int = SCHEDULER_LEASE_TTL_S,
    ) -> None:
        if heartbeat_s < 1 or worker_ttl_s < 2 * heartbeat_s:
            raise ConfigurationError(
                "Worker 心跳与租约参数不合法",
                heartbeat_s=heartbeat_s,
                worker_ttl_s=worker_ttl_s,
            )
        self._executor = executor
        self._heartbeat_s = heartbeat_s
        self._worker_id = worker_id
        self._host_id = host_id
        # 租约 holder 列上限 64：只用 worker_id（host 已写在 worker 租约行里）。
        self._holder = worker_id
        self._queue = JobQueue(database)
        self._workers = WorkerLeaseStore(database, ttl_s=worker_ttl_s)
        self._schedulers = SchedulerLeaseStore(database, ttl_s=scheduler_ttl_s)
        # 资源租约只读：确认停止后的释放由 controller 走 confirm_stopped。
        self._resources = ResourceLeaseStore(database)
        self._lease: WorkerRecord = self._workers.register(
            worker_id,
            host_id,
            capacity_cpus=capacity_cpus,
            capacity_memory_mib=capacity_memory_mib,
        )
        self._heartbeat_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lease_lost = threading.Event()

    # ------------------------------------------------------------------ 属性

    @property
    def worker_id(self) -> str:
        return self._worker_id

    @property
    def host_id(self) -> str:
        return self._host_id

    @property
    def lease(self) -> WorkerRecord:
        return self._lease

    @property
    def resources(self) -> ResourceLeaseStore:
        return self._resources

    # ------------------------------------------------------------------ 生命周期

    def start(self) -> None:
        """启动心跳；重复调用是幂等的。"""

        if self._heartbeat_thread is not None and self._heartbeat_thread.is_alive():
            return
        self._stop_event.clear()
        self._lease_lost.clear()
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop,
            name=f"cda-worker-heartbeat-{self._worker_id}",
            daemon=True,
        )
        self._heartbeat_thread.start()

    def stop(self, *, now=None) -> None:
        """停止心跳并标记 worker 为 STOPPED；不释放任何资源租约。"""

        self._stop_event.set()
        thread = self._heartbeat_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=max(1.0, self._heartbeat_s + 1.0))
        self._heartbeat_thread = None
        try:
            self._workers.stop(self._worker_id, now=now)
        except ChipDesignError:  # pragma: no cover - 停止阶段尽力而为
            LOGGER.warning("worker 停止标记失败 worker=%s", self._worker_id, exc_info=True)

    def _heartbeat_loop(self) -> None:
        while not self._stop_event.wait(self._heartbeat_s):
            try:
                # 心跳不写 last_job_id：执行中的作业已在领取时写回，心跳只续租。
                self._lease = self._workers.heartbeat(self._worker_id)
            except ChipDesignError:
                # 租约被抢占/过期：不再领取；已领取作业的写回会被 fencing 拒绝。
                self._lease_lost.set()
                LOGGER.warning("worker 心跳失败，停止领取 worker=%s", self._worker_id)
                return

    # ------------------------------------------------------------------ 调度

    def run_once(self, *, now=None) -> JobRecord | None:
        """尝试领取并执行一个作业；无可领取作业或未取得调度租约时返回 ``None``。"""

        if self._executor is None:
            raise ConfigurationError(
                "未注入受管执行器：C 批 controller 完成前不开放真实执行",
                worker=self._worker_id,
            )
        if self._lease_lost.is_set():
            return None
        scheduler = self._schedulers.acquire(self._holder, now=now)
        if scheduler is None:
            return None
        # 领取前刷新一次心跳，避免拿着过期租约去抢锁。
        self._lease = self._workers.heartbeat(self._worker_id, now=now)
        claim = self._queue.claim(worker=self._lease, scheduler=scheduler, now=now)
        if claim is None:
            return None
        self._queue.mark_running(
            job_id=claim.job.job_id,
            fencing_token=claim.lease.fencing_token,
            now=now,
        )
        try:
            result = self._executor(claim)
        except ChipDesignError as exc:
            # 执行器明确报错：收口为 BLOCKED，但不确认停止 ⇒ 租约保留。
            self._queue.finish(
                job_id=claim.job.job_id,
                fencing_token=claim.lease.fencing_token,
                outcome=JobOutcome.BLOCKED,
                reason=f"executor_error:{type(exc).__name__}",
                stop_confirmed_by=None,
                now=now,
            )
            raise
        except Exception as exc:  # noqa: BLE001 - 未预期异常同样不能伪造成功
            self._queue.finish(
                job_id=claim.job.job_id,
                fencing_token=claim.lease.fencing_token,
                outcome=JobOutcome.BLOCKED,
                reason=f"executor_crash:{type(exc).__name__}",
                stop_confirmed_by=None,
                now=now,
            )
            raise
        return self._queue.finish(
            job_id=claim.job.job_id,
            fencing_token=claim.lease.fencing_token,
            outcome=result.outcome,
            reason=result.reason,
            stop_confirmed_by=result.stop_confirmed_by,
            now=now,
        )

    def serve_forever(
        self,
        *,
        poll_s: float = DEFAULT_POLL_S,
        stop: threading.Event | None = None,
    ) -> None:
        """持续调度；``stop`` 置位后退出循环（不改变已执行作业的终态）。"""

        if poll_s <= 0:
            raise ConfigurationError("poll_s 必须为正数", poll_s=poll_s)
        self.start()
        stopper = stop if stop is not None else self._stop_event
        while not stopper.is_set() and not self._stop_event.is_set():
            try:
                job = self.run_once()
            except ChipDesignError:
                LOGGER.warning("调度循环捕获错误 worker=%s", self._worker_id, exc_info=True)
                job = None
            if job is None:
                stopper.wait(poll_s)


__all__ = ["DEFAULT_POLL_S", "ExecutionResult", "JobExecutor", "WorkerLoop"]
