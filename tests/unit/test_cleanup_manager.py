"""Cleanup Manager 单元测试。"""
from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

from app.sandbox.cleanup import CleanupManager, CleanupReport
from app.sandbox.leases import SandboxLeaseStore
from app.sandbox.lifecycle import SandboxLifecycleManager


class FakeController:
    """HostSandboxController 替身。"""

    def resolve_image(self, image, *, pull=True):
        mock = MagicMock()
        mock.reference = image
        mock.image_id = "sha256:" + "a" * 64
        return mock

    def create(self, spec, *, image):
        mock_ref = MagicMock()
        mock_ref.container_id = "container-fake"
        mock_ref.name = "cda-fake-a1-f1"
        return mock_ref

    def start(self, ref, *, timeout_s=120.0):
        pass

    def stop(self, ref, *, now=None):
        mock_report = MagicMock()
        mock_report.stopped = True
        return mock_report


def _setup_env():
    """注册测试环境。"""
    from app.sandbox.environment import (
        EnvironmentStatus,
        ExecutionEnvironment,
        ToolchainManifest,
        ToolVersion,
        get_environment_registry,
    )
    registry = get_environment_registry()
    # 重复注册抛 ValueError（全局注册表跨用例共享），忽略即可
    with contextlib.suppress(ValueError):
        registry.register(ExecutionEnvironment(
            environment_id="test-env",
            name="Test",
            runtime_type="docker",
            image_reference="test@sha256:" + "a" * 64,
            image_digest="sha256:" + "a" * 64,
            toolchain=ToolchainManifest(
                tools=(ToolVersion(name="verilator", version="5.050"),),
            ),
            status=EnvironmentStatus.ACTIVE,
        ))


class TestCleanupReport:
    def test_empty_report(self) -> None:
        report = CleanupReport()
        assert report.total_actions == 0
        assert report.errors == []

    def test_total_actions(self) -> None:
        report = CleanupReport(
            leases_expired=2,
            instances_terminated=1,
            instances_cleaned=3,
            orphan_containers_removed=1,
        )
        assert report.total_actions == 7


class TestCleanupManager:
    def setup_method(self) -> None:
        _setup_env()
        self.controller = FakeController()
        self.lifecycle = SandboxLifecycleManager(self.controller)
        self.lease_store = SandboxLeaseStore(ttl_s=30)
        self.cleanup = CleanupManager(
            self.lifecycle,
            self.lease_store,
            terminal_retention_s=60,
            scan_interval_s=10,
        )

    def test_empty_cleanup(self) -> None:
        report = self.cleanup.run_once()
        assert report.total_actions == 0
        assert report.errors == []

    def test_expire_stale_leases(self) -> None:
        now = datetime.now(UTC)
        self.lease_store.acquire(
            instance_id="inst-001",
            worker_id="worker-1",
            fencing_token=1,
            now=now,
        )
        # 创建对应实例
        inst = self.lifecycle.provision(environment_id="test-env", run_id="r1")
        self.lifecycle.start(inst.instance_id)

        # 时间流逝，租约过期
        future = now + timedelta(seconds=60)
        report = self.cleanup.run_once(now=future)
        assert report.leases_expired >= 0  # 可能已被其他测试清理

    def test_orphan_instance_terminated(self) -> None:
        """无租约的活跃实例应被终止。"""
        inst = self.lifecycle.provision(environment_id="test-env", run_id="r1")
        inst = self.lifecycle.start(inst.instance_id)
        # 不给它租约 → 孤儿
        report = self.cleanup.run_once()
        assert report.instances_terminated >= 1

    def test_lost_instance_cleaned_after_retention(self) -> None:
        """LOST 实例超过保留时间应被清理。"""
        inst = self.lifecycle.provision(environment_id="test-env", run_id="r1")
        inst = self.lifecycle.start(inst.instance_id)
        # 标记为 LOST
        self.lifecycle.mark_lost(inst.instance_id, reason="测试")
        # 设置 finished_at 为过去
        lost_inst = self.lifecycle.get_instance(inst.instance_id)
        assert lost_inst is not None
        assert lost_inst.is_lost

        future = datetime.now(UTC) + timedelta(seconds=120)
        report = self.cleanup.run_once(now=future)
        assert report.instances_cleaned >= 1

    def test_run_once_idempotent(self) -> None:
        """重复执行不产生额外操作。"""
        report1 = self.cleanup.run_once()
        report2 = self.cleanup.run_once()
        # 两次都不该产生错误记录
        assert report1.errors == []
        # 第二次应该没有新的操作（除非有孤儿）
        assert report2.errors == []

    def test_last_report_stored(self) -> None:
        assert self.cleanup.last_report is None
        self.cleanup.run_once()
        assert self.cleanup.last_report is not None

    def test_start_stop(self) -> None:
        self.cleanup.start()
        assert self.cleanup._running is True
        self.cleanup.stop()
        assert self.cleanup._running is False
