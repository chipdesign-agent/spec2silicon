"""ORFS 提交的有界后台执行（Phase 12，演示级）。

**边界，别把它当成生产队列**：

* 这是**进程内**执行器，不是 ``platform_jobs`` 统一队列——不跨进程派发、不做 worker
  租约与 fencing。进程重启后残留的 ``running`` 行没有心跳证据，一律由 :meth:`sweep`
  判为 ``failed``（``reason=worker_lost``），绝不猜"应该还在跑"。
* 在飞数量受 ``max_inflight`` 硬约束（默认 1）：满了直接拒绝新提交并抛
  :class:`~app.errors.ConflictError`，不无界堆积、不假装已排队。
* 结论只来自 :class:`~app.tools.eda.orfs.OrfsRunner` 的真实返回：``OK`` 才写
  ``succeeded``；``NOT_INSTALLED`` / ``UNSUPPORTED`` / ``ERROR`` 一律 ``failed``
  并保留 reason。Runner 抛异常同样 ``failed``——**绝不把"没跑成"写成"跑成功了"**。

输入不进 State：RTL 字节在提交时即入 :class:`~app.storage.artifact_store.ArtifactStore`
（本地 + MinIO + MySQL 索引三方落地），``params_json`` 只存 ``ArtifactRef``。因此
入队后即使本地缓存被清，工作线程仍能从权威副本读回同一份字节。
"""
from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.errors import ChipDesignError, ConflictError
from app.events.store import EventStore
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.observability.logging import get_logger
from app.persistence.orfs_run_store import OrfsRunRecord, OrfsRunStore
from app.security.auth_mode import AuthMode
from app.security.execution_authorization import ExecutionAuthorizationGate
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.builtin_flows import ASIC_ORFS_FLOW
from app.tools.eda.orfs import OrfsRunner

logger = get_logger("tools.eda.orfs_manager")

#: 提交时把 RTL 落到 ArtifactStore 用的名字（也是权威副本的取回依据）。
RTL_ARTIFACT_NAME = "orfs_input_rtl"

#: 演示级上限：单模块 RTL 远小于此，超界按滥用拒绝而不是截断将就。
MAX_RTL_BYTES = 256 * 1024

#: 入队后仍未开跑的行，重启回收时的判定阈值（留足一次完整 flow 的余量）。
DEFAULT_STALE_AFTER = timedelta(hours=6)

_SENTINEL = object()


@dataclass(frozen=True)
class OrfsSubmission:
    """提交结果：持久行 + 是否因重复 ``run_id`` 命中既有行。"""

    record: OrfsRunRecord
    queued: bool


class OrfsRunManager:
    """把 ORFS 提交变成"落库 → 有界后台跑 → 回写终态"的编排器。"""

    def __init__(
        self,
        *,
        store: OrfsRunStore,
        artifacts: ArtifactStore,
        runner_factory: Callable[[], OrfsRunner],
        max_inflight: int = 1,
        worker_name: str = "cda-orfs-worker",
        autostart: bool = True,
        execution_gate: ExecutionAuthorizationGate | None = None,
        events: EventStore | None = None,
    ) -> None:
        if max_inflight < 1:
            raise ConflictError("ORFS 并发上限必须 >= 1", max_inflight=max_inflight)
        self._store = store
        self._artifacts = artifacts
        self._runner_factory = runner_factory
        self._execution_gate = execution_gate
        self._events = events
        self._slots = threading.BoundedSemaphore(max_inflight)
        self._max_inflight = max_inflight
        self._worker_name = worker_name
        self._autostart = autostart
        self._pending: queue.Queue[Any] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._queued: set[str] = set()

    @property
    def max_inflight(self) -> int:
        return self._max_inflight

    @property
    def running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------ 提交

    def submit(
        self,
        *,
        scope: ResourceScope,
        run_id: str,
        design_id: str,
        revision_id: str,
        rtl_path: str | None = None,
        requested_by: str,
        rtl_source: bytes,
        top: str,
        platform: str = "sky130hd",
        clock_port: str = "clk",
        clock_period_ns: float = 10.0,
        core_utilization: int = 40,
        timeout_s: float = 3600.0,
        expected_image: str | None = None,
        expected_resources: dict[str, int | str] | None = None,
        experiment_id: str | None = None,
        physical_change: dict[str, Any] | None = None,
        authorization: dict[str, Any] | None = None,
    ) -> OrfsSubmission:
        """先占额度、再落库、最后入队：任一步失败都不留下"看似已排队"的行。"""
        if self._execution_gate is not None:
            self._execution_gate.check_orfs(authorization, scope, run_id, requested_by)
        if not rtl_source:
            raise ConflictError("RTL 源为空，拒绝提交")
        if len(rtl_source) > MAX_RTL_BYTES:
            raise ConflictError("RTL 源超出上界", limit=MAX_RTL_BYTES, actual=len(rtl_source))
        if not self._slots.acquire(blocking=False):
            raise ConflictError(
                "ORFS 在飞数量已达上限，稍后重试", max_inflight=self._max_inflight
            )
        try:
            # 入队即入索引：Worker 之后只凭 ArtifactRef 取字节，不在内存里私存正文。
            ref = self._artifacts.put_bytes(
                run_id=run_id, name=RTL_ARTIFACT_NAME, data=rtl_source, kind=ArtifactKind.RTL
            )
            params: dict[str, Any] = {
                "flow_version": ASIC_ORFS_FLOW.version,
                "rtl_ref": ref.model_dump(mode="json"),
                "top": top,
                "platform": platform,
                "clock_port": clock_port,
                "clock_period_ns": clock_period_ns,
                "core_utilization": core_utilization,
                "timeout_s": timeout_s,
            }
            if physical_change is not None:
                params["physical_change"] = physical_change
            if rtl_path is not None:
                params["rtl_path"] = rtl_path
            if expected_image is not None:
                params["expected_image"] = expected_image
            if expected_resources is not None:
                params["expected_resources"] = expected_resources
            if experiment_id is not None:
                params["experiment_id"] = experiment_id
            if authorization is not None:
                params["authorization"] = authorization
            record = self._store.submit(
                scope=scope, run_id=run_id, design_id=design_id, revision_id=revision_id,
                top_module=top, platform=platform, requested_by=requested_by, params=params,
            )
            if record.status != "pending":
                # 命中既有行（重复提交）：不再排队，额度立刻归还。
                self._slots.release()
                return OrfsSubmission(record=record, queued=False)
            self._enqueue(scope, run_id)
        except BaseException:
            self._slots.release()
            raise
        return OrfsSubmission(record=record, queued=True)

    def resume_pending(self, *, scope: ResourceScope, run_id: str) -> None:
        """Recover a persisted pending run after an API process restart."""
        record = self.get_run(scope=scope, run_id=run_id)
        if record is None or record.status != "pending" or not self._slots.acquire(blocking=False):
            return
        try:
            self._enqueue(scope, run_id)
        except BaseException:
            self._slots.release()
            raise

    def _enqueue(self, scope: ResourceScope, run_id: str) -> None:
        self._ensure_worker()
        with self._lock:
            if run_id in self._queued:
                self._slots.release()
                return
            self._queued.add(run_id)
            self._pending.put((scope, run_id))

    def _release(self, run_id: str) -> None:
        with self._lock:
            self._queued.discard(run_id)
        self._slots.release()

    # ------------------------------------------------------------------ 执行

    def _ensure_worker(self) -> None:
        if not self._autostart:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(
                target=self._loop, name=self._worker_name, daemon=True
            )
            self._thread.start()

    def start(self) -> None:
        """显式启动后台线程（``autostart=False`` 时配合 :meth:`drain` 使用）。"""
        self._ensure_worker()

    def _loop(self) -> None:
        while True:
            item = self._pending.get()
            if item is _SENTINEL:
                self._pending.task_done()
                return
            scope, run_id = item  # type: ignore[misc]
            try:
                self._execute(scope=scope, run_id=run_id)
            except Exception:  # noqa: BLE001 - 后台线程绝不能把异常吞成"仍在运行"
                logger.exception("orfs worker crashed", extra={"orfs_run_id": run_id})
                self._mark_failed(scope=scope, run_id=run_id, reason="worker_exception")
            finally:
                self._pending.task_done()
                self._release(run_id)

    def drain(self, *, limit: int = 1) -> int:
        """同步消费队列（测试与 CLI 用），不启后台线程；返回实际执行条数。"""
        done = 0
        while done < max(1, int(limit)):
            try:
                item = self._pending.get_nowait()
            except queue.Empty:
                return done
            if item is _SENTINEL:
                self._pending.task_done()
                continue
            scope, run_id = item  # type: ignore[misc]
            try:
                self._execute(scope=scope, run_id=run_id)
            finally:
                self._pending.task_done()
                self._release(run_id)
            done += 1
        return done

    def _execute(self, *, scope: ResourceScope, run_id: str) -> None:
        if not self._store.claim(scope=scope, run_id=run_id):
            return  # 已被领取或已终态：CAS 说了算，不重复执行
        record = self._store.get(scope=scope, run_id=run_id)
        if record is None:  # 理论上不会发生：claim 刚成功。缺行只能报失败。
            return
        params = record.params

        def recheck() -> None:
            if self._execution_gate is not None:
                self._execution_gate.check_orfs(params.get("authorization"), scope, run_id, record.requested_by)

        try:
            recheck()
        except Exception as exc:
            self._mark_failed(scope=scope, run_id=run_id,
                              reason=f"authorization_failed: {getattr(exc, 'code', type(exc).__name__)}")
            return
        try:
            runner = self._runner_factory()
        except ChipDesignError as exc:
            self._store.finish(
                scope=scope, run_id=run_id, status="failed",
                reason=f"runner_unavailable: {getattr(exc, 'code', exc.__class__.__name__)}",
            )
            return
        except Exception as exc:  # noqa: BLE001 - 装配失败也必须落终态
            self._store.finish(
                scope=scope, run_id=run_id, status="failed",
                reason=f"runner_unavailable: {exc.__class__.__name__}",
            )
            return

        try:
            expected_image = params.get("expected_image")
            if expected_image and runner.executor.sandbox_image != expected_image:
                raise ConflictError("ORFS 试验的冻结执行镜像已变更")
            expected_resources = params.get("expected_resources")
            if expected_resources and runner.executor.sandbox_resources != expected_resources:
                raise ConflictError("ORFS 试验的冻结资源配置已变更")
            rtl = self._load_rtl(params)
            from app.tools.eda.physical_changes import Change
            change = Change.model_validate(params['physical_change']) if 'physical_change' in params else None
            if self._events is not None and isinstance(runner, OrfsRunner):
                def publish(data: dict[str, object]) -> None:
                    try:
                        self._events.append_now(scope=scope, run_id=run_id,
                                                kind="resource_issue" if data.get("cause") else "resource_sample",
                                                payload={"origin": "orfs", **data})
                    except Exception as exc:
                        logger.warning("Resource event unavailable", extra={"run_id": run_id, "error_type": type(exc).__name__})
                runner.resource_sink = publish
            report = runner.run(
                constraint=change.constraint() if change else None,
                rtl_source=rtl,
                top=str(params.get("top") or record.top_module),
                platform=str(params.get("platform") or record.platform),
                clock_port=str(params.get("clock_port") or "clk"),
                clock_period_ns=float(params.get("clock_period_ns", 10.0)),
                core_utilization=int(params.get("core_utilization", 40)),
                timeout_s=float(params.get("timeout_s", 3600.0)),
            )
        except ChipDesignError as exc:
            self._store.finish(
                scope=scope, run_id=run_id, status="failed",
                reason=f"{getattr(exc, 'code', exc.__class__.__name__)}: {exc}",
            )
            return
        except Exception as exc:  # noqa: BLE001 - 非预期异常同样落 failed，不留 running
            self._store.finish(
                scope=scope, run_id=run_id, status="failed",
                reason=f"{exc.__class__.__name__}: {exc}",
            )
            return

        # A non-interruptible runner may have finished after access was revoked.
        try:
            recheck()
        except Exception as exc:
            self._mark_failed(scope=scope, run_id=run_id,
                              reason=f"authorization_failed: {getattr(exc, 'code', type(exc).__name__)}")
            return
        status = "succeeded" if report.status == "OK" else "failed"
        self._store.finish(
            scope=scope, run_id=run_id, status=status,  # type: ignore[arg-type]
            report=report, reason=report.reason or f"orfs_status_{report.status}",
        )
        logger.info(
            "orfs run finished",
            extra={"orfs_run_id": run_id, "status": status, "isolation": report.isolation},
        )

    def _load_rtl(self, params: dict[str, Any]) -> bytes:
        raw = params.get("rtl_ref")
        if not isinstance(raw, dict):
            raise ConflictError("提交参数缺少 rtl_ref，无法取回输入")
        ref = ArtifactRef.model_validate(raw)
        data = self._artifacts.read_bytes(ref)
        if not data:
            raise ConflictError("取回的 RTL 输入为空")
        if len(data) > MAX_RTL_BYTES:
            raise ConflictError("取回的 RTL 输入超出上界", limit=MAX_RTL_BYTES, actual=len(data))
        return data

    def _mark_failed(self, *, scope: ResourceScope, run_id: str, reason: str) -> None:
        try:
            self._store.finish(scope=scope, run_id=run_id, status="failed", reason=reason)
        except ChipDesignError:
            logger.exception("orfs 终态回写失败", extra={"orfs_run_id": run_id})

    # ------------------------------------------------------------------ 回收

    def get_run(self, *, scope: ResourceScope, run_id: str) -> OrfsRunRecord | None:
        """读回一次提交（仅凭 ``run_id`` + 作域）：供轮询端点调用。"""
        return self._store.get(scope=scope, run_id=run_id)

    def list_runs(
        self, *, scope: ResourceScope, limit: int = 20, design_id: str | None = None,
    ) -> list[OrfsRunRecord]:
        """列出作域内最近提交（含失败历史，不覆盖）。"""
        return self._store.list_recent(scope=scope, limit=limit, design_id=design_id)

    def sweep(self, *, scope: ResourceScope, stale_before: datetime | None = None) -> int:
        """把上次进程遗留的 ``running`` 判为失败；返回受影响行数。"""
        cutoff = stale_before or (datetime.now(UTC) - DEFAULT_STALE_AFTER)
        return self._store.abandon_running(scope=scope, older_than=cutoff)

    def shutdown(self, *, join_timeout_s: float = 5.0) -> None:
        """停止后台线程：哨兵唤醒 + 有界等待。跑不完的行由下次 sweep 收口。"""
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is None or not thread.is_alive():
            return
        self._pending.put(_SENTINEL)
        thread.join(timeout=join_timeout_s)


def _default_runner_factory(artifacts: ArtifactStore) -> Callable[[], OrfsRunner]:
    """生产装配：每次执行新起一个沙箱执行器（``untrusted`` 默认 True）。

    ``eda_executor`` 延迟导入——后台执行器不该在模块 import 期就把 docker 依赖
    拖进 API 进程；真正领到任务时再解析沙箱计划。
    """
    from app.runtime.isolation import eda_executor

    def _make() -> OrfsRunner:
        executor, _plan = eda_executor(trusted=False)
        return OrfsRunner(executor, artifacts)

    return _make


def build_orfs_manager(
    *, database: Any, artifacts: ArtifactStore, max_inflight: int = 1, mode: AuthMode | None = None
) -> OrfsRunManager:
    """把 ``OrfsRunStore`` + 沙箱 Runner 工厂 + 有界 worker 装成一个管理器。

    放在工具层而非 API controller：装配属于工具编排职责，controller 只做请求/授权
    （AGENTS.md：业务逻辑不得写进 API Controller）。``database`` 交给 store 包一层，
    避免 controller 直接依赖持久化构造细节。
    """
    return OrfsRunManager(
        store=OrfsRunStore(database),
        artifacts=artifacts,
        runner_factory=_default_runner_factory(artifacts),
        events=EventStore(database),
        execution_gate=ExecutionAuthorizationGate(database, mode=mode),
        max_inflight=max_inflight,
    )


__all__ = [
    "MAX_RTL_BYTES",
    "RTL_ARTIFACT_NAME",
    "OrfsRunManager",
    "OrfsSubmission",
    "build_orfs_manager",
]
