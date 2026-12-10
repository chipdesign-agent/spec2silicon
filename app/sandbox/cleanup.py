"""Cleanup Manager：孤儿实例回收 + 过期租约清理 + 幂等终止。

职责：
- 扫描过期租约并标记 EXPIRED
- 扫描孤儿实例（无活跃租约 + 非终态）并终止
- 清理已终止但容器未删除的实例
- 发现 HostSandboxController 中的孤儿容器并回收

设计原则：
- 所有操作幂等：重复执行不产生副作用
- 不依赖 finally：Worker 崩溃后由 Cleanup Manager 兜底
- 可配置扫描间隔和保留时间
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.observability.logging import get_logger
from app.sandbox.instance import SandboxInstance
from app.sandbox.leases import SandboxLeaseStore
from app.sandbox.lifecycle import SandboxLifecycleManager

logger = get_logger("sandbox.cleanup")


@dataclass
class CleanupReport:
    """一次清理周期的结果。"""

    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    leases_expired: int = 0
    instances_terminated: int = 0
    instances_cleaned: int = 0
    orphan_containers_found: int = 0
    orphan_containers_removed: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def total_actions(self) -> int:
        return (
            self.leases_expired
            + self.instances_terminated
            + self.instances_cleaned
            + self.orphan_containers_removed
        )


class CleanupManager:
    """沙箱清理管理器。

    定期扫描并清理：
    1. 过期租约 → 标记 EXPIRED
    2. 孤儿实例（无租约 + 非终态）→ 终止
    3. 已终止实例的残留容器 → 删除
    """

    def __init__(
        self,
        lifecycle: SandboxLifecycleManager,
        lease_store: SandboxLeaseStore,
        *,
        terminal_retention_s: int = 300,  # 终态实例保留 5 分钟
        scan_interval_s: int = 60,        # 每 60 秒扫描一次
    ) -> None:
        self._lifecycle = lifecycle
        self._lease_store = lease_store
        self._terminal_retention_s = terminal_retention_s
        self._scan_interval_s = scan_interval_s
        self._running = False
        self._thread: threading.Thread | None = None
        self._last_report: CleanupReport | None = None

    @property
    def last_report(self) -> CleanupReport | None:
        return self._last_report

    # ------------------------------------------------------------------
    # 单次清理周期
    # ------------------------------------------------------------------

    def run_once(self, *, now: datetime | None = None) -> CleanupReport:
        """执行一次清理周期。幂等。"""
        moment = now or datetime.now(UTC)
        report = CleanupReport(timestamp=moment)

        # 1. 过期租约
        try:
            expired_instances = self._lease_store.expire_stale(now=moment)
            report.leases_expired = len(expired_instances)
        except Exception as exc:
            report.errors.append(f"租约过期扫描失败: {exc}")
            expired_instances = []

        # 2. 孤儿实例：无活跃租约 + 非终态 → 终止
        for instance in self._lifecycle.list_active():
            if self._is_orphan(instance, expired_instances):
                try:
                    self._lifecycle.terminate(
                        instance.instance_id,
                        reason="孤儿实例：无活跃租约",
                    )
                    report.instances_terminated += 1
                except Exception as exc:
                    report.errors.append(
                        f"终止孤儿实例 {instance.instance_id} 失败: {exc}"
                    )

        # 3. 丢失实例：LOST 状态超过保留时间 → 标记清理
        for instance in self._lifecycle.list_lost():
            if self._should_clean_lost(instance, moment):
                try:
                    self._lifecycle.terminate(
                        instance.instance_id,
                        reason="LOST 实例超时清理",
                    )
                    report.instances_cleaned += 1
                except Exception as exc:
                    report.errors.append(
                        f"清理 LOST 实例 {instance.instance_id} 失败: {exc}"
                    )

        if report.errors:
            logger.warning(
                "清理周期完成（有错误）",
                extra={
                    "expired": report.leases_expired,
                    "terminated": report.instances_terminated,
                    "errors": len(report.errors),
                },
            )
        else:
            logger.debug(
                "清理周期完成",
                extra={
                    "expired": report.leases_expired,
                    "terminated": report.instances_terminated,
                    "cleaned": report.instances_cleaned,
                },
            )

        self._last_report = report
        return report

    def _is_orphan(self, instance: SandboxInstance, expired_instances: list[str]) -> bool:
        """判断实例是否为孤儿：无活跃租约且处于活跃状态。"""
        # 刚刚被标记过期的实例
        if instance.instance_id in expired_instances:
            return True
        # 没有租约的活跃实例
        lease = self._lease_store.get_for_instance(instance.instance_id)
        return lease is None

    def _should_clean_lost(self, instance: SandboxInstance, now: datetime) -> bool:
        """LOST 实例是否超过保留时间。"""
        if instance.finished_at is None:
            # 用最后心跳时间估算
            reference = instance.last_heartbeat_at or instance.created_at
        else:
            reference = instance.finished_at
        age = (now - reference).total_seconds()
        return age > self._terminal_retention_s

    # ------------------------------------------------------------------
    # 后台线程
    # ------------------------------------------------------------------

    def start(self) -> None:
        """启动后台清理线程。"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._loop,
            name="sandbox-cleanup",
            daemon=True,
        )
        self._thread.start()
        logger.info("Cleanup Manager 已启动", extra={"interval_s": self._scan_interval_s})

    def stop(self) -> None:
        """停止后台清理线程。"""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=self._scan_interval_s + 5)
            self._thread = None
        logger.info("Cleanup Manager 已停止")

    def _loop(self) -> None:
        while self._running:
            try:
                self.run_once()
            except Exception as exc:
                logger.error("清理周期异常", extra={"error": str(exc)})
            time.sleep(self._scan_interval_s)
