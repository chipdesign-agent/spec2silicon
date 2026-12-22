"""有界消费 Debug 持久队列；只按冻结发起者授权，不占 EDA 执行资源。"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event, Lock, Thread

from app.errors import ChipDesignError, ConflictError, StorageBackendError
from app.security.scope import ResourceScope
from app.verification.debug_models import DebugExecution
from app.verification.debug_service import DebugService

logger = logging.getLogger(__name__)
_RETRY_REASONS = frozenset({"DEBUG_BUSY", "DEBUG_CAPACITY", "DEBUG_FENCED", "DEBUG_SHUTDOWN"})


class DebugWorker:
    def __init__(self, service: DebugService, *, authorize: Callable[[ResourceScope, str, str], None],
                 capacity: int = 2, poll_s: float = 2.0) -> None:
        if not 1 <= capacity <= 2 or not 0.05 <= poll_s <= 60:
            raise ValueError("Debug 后台容量或轮询间隔超限")
        self._service = service
        self._authorize = authorize
        self._capacity = capacity
        self._poll_s = poll_s
        self._stop = Event()
        self._lock = Lock()
        self._thread: Thread | None = None
        self._pool = ThreadPoolExecutor(max_workers=capacity, thread_name_prefix="cda-debug")
        self._futures: dict[str, Future[None]] = {}

    def start(self) -> None:
        with self._lock:
            if self._stop.is_set():
                raise RuntimeError("已关闭的 Debug Worker 不能重启")
            if self._thread is not None:
                return
            self._thread = Thread(target=self._loop, name="cda-debug-dispatch", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        # 不丢弃已经扣费的调用：等待当前有超时的调用收口，在下个图节点释放租约。
        self._pool.shutdown(wait=True, cancel_futures=True)

    def tick(self) -> int:
        """最多只向线程池提交空闲槽数个任务；数据库仍负责跨进程唯一领取。"""
        with self._lock:
            if self._stop.is_set():
                return 0
            self._futures = {key: future for key, future in self._futures.items() if not future.done()}
            free = self._capacity - len(self._futures)
            if not free:
                return 0
            queued = 0
            options = {"delegated": True} if self._service.delegated else {}
            for scope, run_id in self._service.store.pending(limit=self._capacity, **options):
                if run_id in self._futures:
                    continue
                self._futures[run_id] = self._pool.submit(self._execute, scope, run_id)
                queued += 1
                if queued == free:
                    break
            return queued

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._service.housekeeping()
                self.tick()
            except Exception as exc:  # noqa: BLE001 - 后台边界只记录类型，不泄漏 SQL/端点/凭据
                logger.warning("Debug queue scan unavailable", extra={"error_type": type(exc).__name__})
            self._stop.wait(self._poll_s)

    def _execute(self, scope: ResourceScope, run_id: str) -> None:
        observed_fence: int | None = None

        def authorize(current: DebugExecution) -> None:
            nonlocal observed_fence
            observed_fence = current.fence
            if self._stop.is_set():
                raise ConflictError("Debug Worker 正在停止", reason="DEBUG_SHUTDOWN")
            self._authorize(scope, current.created_by, run_id)

        try:
            self._service.execute(scope=scope, run_id=run_id, authorize=authorize)
        except StorageBackendError:
            # 存储不可用不猜测执行状态；数据库恢复后按 checkpoint/lease 接续。
            logger.warning("Debug storage unavailable", extra={"run_id": run_id})
        except Exception as exc:  # noqa: BLE001 - 隔离单任务故障，其他 Run 继续
            reason = (str(exc.context.get("reason", exc.code))
                      if isinstance(exc, ChipDesignError) else "DEBUG_EXECUTION_ERROR")
            if reason in _RETRY_REASONS:
                return
            if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", reason):
                reason = "DEBUG_EXECUTION_ERROR"
            logger.warning("Debug execution blocked", extra={"run_id": run_id, "reason": reason})
            if observed_fence is not None:
                try:
                    # 只关闭本次实际观察的代次，不推测 initial+1 属于自己。
                    self._service.store.block_unowned(scope=scope, run_id=run_id,
                                                      fence=observed_fence, reason=reason)
                except Exception as store_error:  # noqa: BLE001 - 状态未落地，不伪称已经阻塞
                    logger.warning("Debug blocked state unavailable", extra={
                        "run_id": run_id, "error_type": type(store_error).__name__,
                    })
