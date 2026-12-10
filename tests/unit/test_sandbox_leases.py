"""沙箱级租约、心跳与 Fencing Token 单元测试。"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.sandbox.leases import (
    ConflictError,
    SandboxLeaseState,
    SandboxLeaseStore,
)

# ---------------------------------------------------------------------------
# 租约生命周期
# ---------------------------------------------------------------------------


class TestSandboxLeaseAcquire:
    def test_acquire_success(self) -> None:
        store = SandboxLeaseStore()
        lease = store.acquire(
            instance_id="inst-001",
            worker_id="worker-1",
            fencing_token=1,
        )
        assert lease.state == SandboxLeaseState.ACTIVE
        assert lease.instance_id == "inst-001"
        assert lease.worker_id == "worker-1"
        assert lease.fencing_token == 1

    def test_acquire_duplicate_rejected(self) -> None:
        store = SandboxLeaseStore()
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        with pytest.raises(ConflictError, match="已有活跃租约"):
            store.acquire(instance_id="inst-001", worker_id="worker-2", fencing_token=2)

    def test_acquire_after_release(self) -> None:
        store = SandboxLeaseStore()
        lease1 = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        store.release(lease1.lease_id, worker_id="worker-1")
        lease2 = store.acquire(instance_id="inst-001", worker_id="worker-2", fencing_token=2)
        assert lease2.worker_id == "worker-2"
        assert lease2.fencing_token == 2

    def test_acquire_after_expire(self) -> None:
        store = SandboxLeaseStore(ttl_s=30)
        now = datetime.now(UTC)
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1, now=now)
        # 模拟时间流逝
        future = now + timedelta(seconds=60)
        expired = store.expire_stale(now=future)
        assert "inst-001" in expired
        # 现在可以重新获取
        lease2 = store.acquire(instance_id="inst-001", worker_id="worker-2", fencing_token=2, now=future)
        assert lease2.worker_id == "worker-2"


class TestSandboxLeaseHeartbeat:
    def test_heartbeat_extends_lease(self) -> None:
        store = SandboxLeaseStore(ttl_s=60)
        now = datetime.now(UTC)
        lease = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1, now=now)
        original_expiry = lease.expires_at

        # 30 秒后续期
        later = now + timedelta(seconds=30)
        renewed = store.heartbeat(lease.lease_id, worker_id="worker-1", now=later)
        assert renewed.expires_at > original_expiry
        assert renewed.heartbeat_at == later

    def test_heartbeat_wrong_worker(self) -> None:
        store = SandboxLeaseStore()
        lease = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        with pytest.raises(ConflictError, match="不匹配"):
            store.heartbeat(lease.lease_id, worker_id="worker-2")

    def test_heartbeat_expired_lease(self) -> None:
        store = SandboxLeaseStore(ttl_s=30)
        now = datetime.now(UTC)
        lease = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1, now=now)
        future = now + timedelta(seconds=60)
        with pytest.raises(ConflictError, match="已过期"):
            store.heartbeat(lease.lease_id, worker_id="worker-1", now=future)


class TestSandboxLeaseRelease:
    def test_release_success(self) -> None:
        store = SandboxLeaseStore()
        lease = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        released = store.release(lease.lease_id, worker_id="worker-1")
        assert released.state == SandboxLeaseState.RELEASED
        assert released.released_at is not None

    def test_release_wrong_worker(self) -> None:
        store = SandboxLeaseStore()
        lease = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        with pytest.raises(ConflictError, match="不匹配"):
            store.release(lease.lease_id, worker_id="worker-2")

    def test_release_clears_instance_mapping(self) -> None:
        store = SandboxLeaseStore()
        lease = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        store.release(lease.lease_id, worker_id="worker-1")
        assert store.get_for_instance("inst-001") is None


class TestSandboxLeaseRevoke:
    def test_revoke_success(self) -> None:
        store = SandboxLeaseStore()
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        revoked = store.revoke("inst-001", reason="Worker LOST")
        assert revoked is not None
        assert revoked.state == SandboxLeaseState.REVOKED

    def test_revoke_nonexistent(self) -> None:
        store = SandboxLeaseStore()
        assert store.revoke("nonexistent") is None

    def test_revoke_already_released(self) -> None:
        store = SandboxLeaseStore()
        lease = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        store.release(lease.lease_id, worker_id="worker-1")
        assert store.revoke("inst-001") is None


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------


class TestSandboxLeaseQuery:
    def test_get_existing(self) -> None:
        store = SandboxLeaseStore()
        lease = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        assert store.get(lease.lease_id) is lease

    def test_get_nonexistent(self) -> None:
        store = SandboxLeaseStore()
        assert store.get("nonexistent") is None

    def test_get_for_instance(self) -> None:
        store = SandboxLeaseStore()
        lease = store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        assert store.get_for_instance("inst-001") is lease

    def test_is_holder(self) -> None:
        store = SandboxLeaseStore()
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1)
        assert store.is_holder("inst-001", "worker-1") is True
        assert store.is_holder("inst-001", "worker-2") is False
        assert store.is_holder("nonexistent", "worker-1") is False


# ---------------------------------------------------------------------------
# Fencing Token 校验
# ---------------------------------------------------------------------------


class TestFencingCheck:
    def test_valid_fencing(self) -> None:
        store = SandboxLeaseStore()
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=5)
        decision = store.check_fencing(
            instance_id="inst-001",
            worker_id="worker-1",
            fencing_token=5,
        )
        assert decision.accepted is True
        assert decision.current_token == 5

    def test_wrong_fencing_token(self) -> None:
        store = SandboxLeaseStore()
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=5)
        decision = store.check_fencing(
            instance_id="inst-001",
            worker_id="worker-1",
            fencing_token=3,  # 旧 token
        )
        assert decision.accepted is False
        assert "fencing token 不匹配" in decision.reason

    def test_wrong_worker(self) -> None:
        store = SandboxLeaseStore()
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=5)
        decision = store.check_fencing(
            instance_id="inst-001",
            worker_id="worker-2",  # 不同 worker
            fencing_token=5,
        )
        assert decision.accepted is False
        assert "worker 不匹配" in decision.reason

    def test_expired_lease_rejected(self) -> None:
        store = SandboxLeaseStore(ttl_s=30)
        now = datetime.now(UTC)
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=5, now=now)
        future = now + timedelta(seconds=60)
        store.expire_stale(now=future)
        decision = store.check_fencing(
            instance_id="inst-001",
            worker_id="worker-1",
            fencing_token=5,
        )
        assert decision.accepted is False

    def test_no_lease_rejected(self) -> None:
        store = SandboxLeaseStore()
        decision = store.check_fencing(
            instance_id="inst-001",
            worker_id="worker-1",
            fencing_token=1,
        )
        assert decision.accepted is False
        assert "无租约" in decision.reason

    def test_double_submit_rejected(self) -> None:
        store = SandboxLeaseStore()
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=5)
        # 第一次提交
        assert store.mark_result_submitted(instance_id="inst-001", fencing_token=5) is True
        # 第二次提交
        decision = store.check_fencing(
            instance_id="inst-001",
            worker_id="worker-1",
            fencing_token=5,
        )
        assert decision.accepted is False
        assert "已提交" in decision.reason


class TestMarkResultSubmitted:
    def test_mark_success(self) -> None:
        store = SandboxLeaseStore()
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=5)
        assert store.mark_result_submitted(instance_id="inst-001", fencing_token=5) is True

    def test_mark_wrong_token(self) -> None:
        store = SandboxLeaseStore()
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=5)
        assert store.mark_result_submitted(instance_id="inst-001", fencing_token=3) is False

    def test_mark_no_lease(self) -> None:
        store = SandboxLeaseStore()
        assert store.mark_result_submitted(instance_id="inst-001", fencing_token=1) is False


# ---------------------------------------------------------------------------
# 过期扫描
# ---------------------------------------------------------------------------


class TestExpireStale:
    def test_expire_active_leases(self) -> None:
        store = SandboxLeaseStore(ttl_s=30)
        now = datetime.now(UTC)
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1, now=now)
        store.acquire(instance_id="inst-002", worker_id="worker-1", fencing_token=1, now=now)

        future = now + timedelta(seconds=60)
        expired = store.expire_stale(now=future)
        assert len(expired) == 2
        assert "inst-001" in expired
        assert "inst-002" in expired

    def test_expire_skips_fresh_leases(self) -> None:
        store = SandboxLeaseStore(ttl_s=120)
        now = datetime.now(UTC)
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1, now=now)

        future = now + timedelta(seconds=30)
        expired = store.expire_stale(now=future)
        assert len(expired) == 0

    def test_expire_idempotent(self) -> None:
        store = SandboxLeaseStore(ttl_s=30)
        now = datetime.now(UTC)
        store.acquire(instance_id="inst-001", worker_id="worker-1", fencing_token=1, now=now)

        future = now + timedelta(seconds=60)
        expired1 = store.expire_stale(now=future)
        expired2 = store.expire_stale(now=future)
        assert len(expired1) == 1
        assert len(expired2) == 0  # 已过期，不再重复


# ---------------------------------------------------------------------------
# 配置验证
# ---------------------------------------------------------------------------


class TestStoreConfig:
    def test_ttl_too_small(self) -> None:
        with pytest.raises(ValueError):
            SandboxLeaseStore(ttl_s=10)

    def test_ttl_too_large(self) -> None:
        with pytest.raises(ValueError):
            SandboxLeaseStore(ttl_s=1000)

    def test_valid_config(self) -> None:
        store = SandboxLeaseStore(ttl_s=120, heartbeat_s=30)
        assert store.ttl_s == 120
        assert store.heartbeat_s == 30


# ---------------------------------------------------------------------------
# 场景测试：旧 Attempt 不能覆盖新 Attempt
# ---------------------------------------------------------------------------


class TestStaleAttemptRejection:
    """核心场景：Attempt 1 失效 → Attempt 2 接管 → Attempt 1 恢复 → 必须拒绝。"""

    def test_stale_attempt_rejected(self) -> None:
        store = SandboxLeaseStore()

        # Attempt 1 获取租约
        lease1 = store.acquire(
            instance_id="inst-001", worker_id="worker-1", fencing_token=1,
        )
        assert lease1.fencing_token == 1

        # Attempt 1 失效（Worker 崩溃），租约过期
        now = datetime.now(UTC)
        future = now + timedelta(seconds=store.ttl_s + 10)
        store.expire_stale(now=future)

        # Attempt 2 接管，fencing_token 递增
        lease2 = store.acquire(
            instance_id="inst-001", worker_id="worker-2", fencing_token=2, now=future,
        )
        assert lease2.fencing_token == 2

        # Attempt 1 恢复，尝试提交结果
        decision = store.check_fencing(
            instance_id="inst-001",
            worker_id="worker-1",
            fencing_token=1,
        )
        # 必须拒绝：worker 不匹配（Attempt 2 已接管）
        assert decision.accepted is False
        assert "worker 不匹配" in decision.reason or "fencing token 不匹配" in decision.reason

        # Attempt 2 提交结果
        decision2 = store.check_fencing(
            instance_id="inst-001",
            worker_id="worker-2",
            fencing_token=2,
        )
        assert decision2.accepted is True
        assert store.mark_result_submitted(instance_id="inst-001", fencing_token=2) is True
