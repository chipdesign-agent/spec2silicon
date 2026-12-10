"""沙箱级租约、心跳与 Fencing Token 校验。

与 Worker 级租约的边界：
- WorkerLeaseStore 管 Worker 进程的生命周期（心跳、TTL、LOST 标记）
- SandboxLeaseStore 管 SandboxInstance 的执行授权（哪个 Worker 拥有哪个实例）
- 两者独立但协作：Worker 租约过期 → 其持有的沙箱租约一并失效

Fencing 规则：
- 每个 instance 的 fencing_token 单调递增
- 结果提交必须匹配当前 fencing_token
- 旧 Attempt 恢复后不能覆盖新 Attempt 的结果
"""
from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.observability.logging import get_logger

logger = get_logger("sandbox.leases")


# ---------------------------------------------------------------------------
# 模型
# ---------------------------------------------------------------------------


class SandboxLeaseState(StrEnum):
    """沙箱租约状态。"""

    ACTIVE = "active"        # 租约有效，Worker 可提交结果
    EXPIRED = "expired"      # 心跳超时，租约过期
    RELEASED = "released"    # 正常释放（执行完成）
    REVOKED = "revoked"      # 强制撤销（Worker LOST / fencing 冲突）


class SandboxLease(BaseModel):
    """一个 Sandbox 实例的租约。

    绑定 instance_id + worker_id + fencing_token，
    只有持有匹配租约的 Worker 才能提交该实例的结果。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    lease_id: str = Field(min_length=1)
    instance_id: str = Field(min_length=1)
    worker_id: str = Field(min_length=1)
    fencing_token: int = Field(ge=1)
    state: SandboxLeaseState = SandboxLeaseState.ACTIVE

    # 时间
    acquired_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    heartbeat_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime
    released_at: datetime | None = None

    # 结果提交记录
    result_submitted: bool = False
    result_fencing_token: int | None = None


class FencingDecision(BaseModel):
    """Fencing 校验结论。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    accepted: bool
    reason: str = ""
    current_token: int = 0
    submitted_token: int = 0


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

DEFAULT_LEASE_TTL_S = 120       # 租约有效期 2 分钟
DEFAULT_HEARTBEAT_S = 15        # 心跳间隔 15 秒
MIN_LEASE_TTL_S = 30            # 最短 30 秒
MAX_LEASE_TTL_S = 600           # 最长 10 分钟


# ---------------------------------------------------------------------------
# SandboxLeaseStore
# ---------------------------------------------------------------------------


class SandboxLeaseStore:
    """沙箱租约存储（内存实现）。

    线程安全：使用锁保护并发访问。
    生产环境应替换为 MySQL 实现。
    """

    def __init__(
        self,
        *,
        ttl_s: int = DEFAULT_LEASE_TTL_S,
        heartbeat_s: int = DEFAULT_HEARTBEAT_S,
    ) -> None:
        if not MIN_LEASE_TTL_S <= ttl_s <= MAX_LEASE_TTL_S:
            raise ValueError(f"ttl_s 必须在 {MIN_LEASE_TTL_S}..{MAX_LEASE_TTL_S} 范围内")
        self._ttl_s = ttl_s
        self._heartbeat_s = heartbeat_s
        self._leases: dict[str, SandboxLease] = {}  # lease_id → lease
        self._instance_leases: dict[str, str] = {}  # instance_id → lease_id
        self._lock = threading.Lock()

    @property
    def ttl_s(self) -> int:
        return self._ttl_s

    @property
    def heartbeat_s(self) -> int:
        return self._heartbeat_s

    # ------------------------------------------------------------------
    # 租约生命周期
    # ------------------------------------------------------------------

    def acquire(
        self,
        *,
        instance_id: str,
        worker_id: str,
        fencing_token: int,
        now: datetime | None = None,
    ) -> SandboxLease:
        """获取实例租约。

        同一实例同时只能有一个 ACTIVE 租约。
        """
        moment = now or datetime.now(UTC)
        expires = moment + timedelta(seconds=self._ttl_s)

        with self._lock:
            # 检查是否已有活跃租约
            existing_lease_id = self._instance_leases.get(instance_id)
            if existing_lease_id:
                existing = self._leases[existing_lease_id]
                if existing.state == SandboxLeaseState.ACTIVE and existing.expires_at > moment:
                    raise ConflictError(
                        "实例已有活跃租约",
                        instance_id=instance_id,
                        holder=existing.worker_id,
                        expires_at=existing.expires_at.isoformat(),
                    )

            lease_id = f"slease-{uuid.uuid4().hex[:16]}"
            lease = SandboxLease(
                lease_id=lease_id,
                instance_id=instance_id,
                worker_id=worker_id,
                fencing_token=fencing_token,
                acquired_at=moment,
                heartbeat_at=moment,
                expires_at=expires,
            )
            self._leases[lease_id] = lease
            self._instance_leases[instance_id] = lease_id
            return lease

    def heartbeat(
        self,
        lease_id: str,
        *,
        worker_id: str,
        now: datetime | None = None,
    ) -> SandboxLease:
        """续期心跳。"""
        moment = now or datetime.now(UTC)
        expires = moment + timedelta(seconds=self._ttl_s)

        with self._lock:
            lease = self._leases.get(lease_id)
            if lease is None:
                raise ConflictError("租约不存在", lease_id=lease_id)
            if lease.worker_id != worker_id:
                raise ConflictError(
                    "心跳 worker 与租约持有者不匹配",
                    lease_id=lease_id,
                    expected=lease.worker_id,
                    actual=worker_id,
                )
            if lease.state != SandboxLeaseState.ACTIVE:
                raise ConflictError(
                    "租约不是 ACTIVE 状态",
                    lease_id=lease_id,
                    state=lease.state.value,
                )
            if lease.expires_at <= moment:
                # 已过期，标记为 EXPIRED
                expired = lease.model_copy(update={
                    "state": SandboxLeaseState.EXPIRED,
                })
                self._leases[lease_id] = expired
                raise ConflictError("租约已过期", lease_id=lease_id)

            renewed = lease.model_copy(update={
                "heartbeat_at": moment,
                "expires_at": expires,
            })
            self._leases[lease_id] = renewed
            return renewed

    def release(
        self,
        lease_id: str,
        *,
        worker_id: str,
        now: datetime | None = None,
    ) -> SandboxLease:
        """正常释放租约。"""
        moment = now or datetime.now(UTC)

        with self._lock:
            lease = self._leases.get(lease_id)
            if lease is None:
                raise ConflictError("租约不存在", lease_id=lease_id)
            if lease.worker_id != worker_id:
                raise ConflictError(
                    "释放 worker 与租约持有者不匹配",
                    lease_id=lease_id,
                )

            released = lease.model_copy(update={
                "state": SandboxLeaseState.RELEASED,
                "released_at": moment,
            })
            self._leases[lease_id] = released
            # 清除实例→租约映射
            if self._instance_leases.get(lease.instance_id) == lease_id:
                del self._instance_leases[lease.instance_id]
            return released

    def revoke(
        self,
        instance_id: str,
        *,
        reason: str = "",
        now: datetime | None = None,
    ) -> SandboxLease | None:
        """强制撤销实例的租约（Worker LOST / fencing 冲突）。"""
        moment = now or datetime.now(UTC)

        with self._lock:
            lease_id = self._instance_leases.get(instance_id)
            if lease_id is None:
                return None
            lease = self._leases[lease_id]
            if lease.state in (SandboxLeaseState.RELEASED, SandboxLeaseState.REVOKED):
                return None

            revoked = lease.model_copy(update={
                "state": SandboxLeaseState.REVOKED,
                "released_at": moment,
            })
            self._leases[lease_id] = revoked
            del self._instance_leases[instance_id]
            logger.warning(
                "沙箱租约强制撤销",
                extra={"instance": instance_id, "reason": reason},
            )
            return revoked

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    def get(self, lease_id: str) -> SandboxLease | None:
        with self._lock:
            return self._leases.get(lease_id)

    def get_for_instance(self, instance_id: str) -> SandboxLease | None:
        with self._lock:
            lease_id = self._instance_leases.get(instance_id)
            if lease_id is None:
                return None
            return self._leases.get(lease_id)

    def is_holder(self, instance_id: str, worker_id: str) -> bool:
        """检查 worker 是否持有实例的活跃租约。"""
        with self._lock:
            lease_id = self._instance_leases.get(instance_id)
            if lease_id is None:
                return False
            lease = self._leases.get(lease_id)
            if lease is None:
                return False
            return (
                lease.state == SandboxLeaseState.ACTIVE
                and lease.worker_id == worker_id
                and lease.expires_at > datetime.now(UTC)
            )

    # ------------------------------------------------------------------
    # Fencing Token 校验
    # ------------------------------------------------------------------

    def check_fencing(
        self,
        *,
        instance_id: str,
        worker_id: str,
        fencing_token: int,
    ) -> FencingDecision:
        """校验结果提交的 fencing token。

        必须同时满足：
        1. Worker 持有活跃租约
        2. fencing_token 与租约匹配
        3. 尚未提交过结果
        """
        with self._lock:
            lease_id = self._instance_leases.get(instance_id)
            if lease_id is None:
                return FencingDecision(
                    accepted=False,
                    reason="实例无租约",
                    submitted_token=fencing_token,
                )

            lease = self._leases[lease_id]
            now = datetime.now(UTC)

            # 检查租约状态
            if lease.state != SandboxLeaseState.ACTIVE:
                return FencingDecision(
                    accepted=False,
                    reason=f"租约状态: {lease.state.value}",
                    current_token=lease.fencing_token,
                    submitted_token=fencing_token,
                )

            # 检查过期
            if lease.expires_at <= now:
                return FencingDecision(
                    accepted=False,
                    reason="租约已过期",
                    current_token=lease.fencing_token,
                    submitted_token=fencing_token,
                )

            # 检查 worker
            if lease.worker_id != worker_id:
                return FencingDecision(
                    accepted=False,
                    reason=f"worker 不匹配: 期望 {lease.worker_id}, 实际 {worker_id}",
                    current_token=lease.fencing_token,
                    submitted_token=fencing_token,
                )

            # 检查 fencing token
            if fencing_token != lease.fencing_token:
                return FencingDecision(
                    accepted=False,
                    reason=f"fencing token 不匹配: 期望 {lease.fencing_token}, 实际 {fencing_token}",
                    current_token=lease.fencing_token,
                    submitted_token=fencing_token,
                )

            # 检查是否已提交
            if lease.result_submitted:
                return FencingDecision(
                    accepted=False,
                    reason="结果已提交，拒绝重复写入",
                    current_token=lease.fencing_token,
                    submitted_token=fencing_token,
                )

            return FencingDecision(
                accepted=True,
                current_token=lease.fencing_token,
                submitted_token=fencing_token,
            )

    def mark_result_submitted(
        self,
        *,
        instance_id: str,
        fencing_token: int,
    ) -> bool:
        """标记结果已提交，防止重复写入。"""
        with self._lock:
            lease_id = self._instance_leases.get(instance_id)
            if lease_id is None:
                return False
            lease = self._leases[lease_id]
            if lease.fencing_token != fencing_token or lease.result_submitted:
                return False
            updated = lease.model_copy(update={
                "result_submitted": True,
                "result_fencing_token": fencing_token,
            })
            self._leases[lease_id] = updated
            return True

    # ------------------------------------------------------------------
    # 过期扫描
    # ------------------------------------------------------------------

    def expire_stale(self, *, now: datetime | None = None) -> list[str]:
        """扫描并标记过期的租约，返回受影响的 instance_id 列表。"""
        moment = now or datetime.now(UTC)
        expired_instances: list[str] = []

        with self._lock:
            for lease_id, lease in list(self._leases.items()):
                if (
                    lease.state == SandboxLeaseState.ACTIVE
                    and lease.expires_at <= moment
                ):
                    expired = lease.model_copy(update={
                        "state": SandboxLeaseState.EXPIRED,
                    })
                    self._leases[lease_id] = expired
                    if self._instance_leases.get(lease.instance_id) == lease_id:
                        del self._instance_leases[lease.instance_id]
                    expired_instances.append(lease.instance_id)
                    logger.warning(
                        "沙箱租约过期",
                        extra={
                            "instance": lease.instance_id,
                            "worker": lease.worker_id,
                            "expired_at": lease.expires_at.isoformat(),
                        },
                    )

        return expired_instances


class ConflictError(Exception):
    """租约冲突。"""

    def __init__(self, message: str = "", **kwargs: object) -> None:
        detail = ", ".join(f"{k}={v}" for k, v in kwargs.items())
        full = f"{message} ({detail})" if detail else message
        super().__init__(full)
