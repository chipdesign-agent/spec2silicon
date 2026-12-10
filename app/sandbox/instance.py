"""SandboxInstance 状态机：受管执行实例的完整生命周期。

将 Sandbox 从匿名 Docker 容器提升为有身份、有状态、有租约的执行实例。

状态转换图：

    PENDING ──→ PROVISIONING ──→ READY ──→ RUNNING ──→ SUCCEEDED
        │            │               │          │
        │            ↓               │          ↓
        │        (失败)              │       FAILED
        │            │               │          │
        ↓            ↓               ↓          ↓
     (取消)      TERMINATING ←── TERMINATING ←──┘
                    │
                    ↓
               TERMINATED

    任何活跃状态 ──→ LOST（心跳丢失/Worker 崩溃）

设计原则：
- 状态转换必须显式，禁止非法跳转
- 每次转换带时间戳和原因
- 实例与 Environment / ResourceProfile / SecurityProfile 绑定
- 实例与 Fencing Token 绑定，防止旧执行覆盖新结果
"""
from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class InstanceState(StrEnum):
    """Sandbox 实例状态。"""

    PENDING = "pending"              # 已创建，等待资源分配
    PROVISIONING = "provisioning"    # 正在创建容器/分配资源
    READY = "ready"                  # 容器已创建，等待启动
    RUNNING = "running"              # 正在执行
    SUCCEEDED = "succeeded"          # 执行成功
    FAILED = "failed"                # 执行失败
    TIMED_OUT = "timed_out"          # 执行超时
    TERMINATING = "terminating"      # 正在终止
    TERMINATED = "terminated"        # 已终止
    LOST = "lost"                    # 心跳丢失/Worker 崩溃


#: 合法状态转换表。
VALID_TRANSITIONS: dict[InstanceState, frozenset[InstanceState]] = {
    InstanceState.PENDING: frozenset({
        InstanceState.PROVISIONING,
        InstanceState.TERMINATING,  # 取消
        InstanceState.LOST,
    }),
    InstanceState.PROVISIONING: frozenset({
        InstanceState.READY,
        InstanceState.FAILED,       # 创建失败
        InstanceState.TERMINATING,
        InstanceState.LOST,
    }),
    InstanceState.READY: frozenset({
        InstanceState.RUNNING,
        InstanceState.TERMINATING,  # 取消
        InstanceState.LOST,
    }),
    InstanceState.RUNNING: frozenset({
        InstanceState.SUCCEEDED,
        InstanceState.FAILED,
        InstanceState.TIMED_OUT,
        InstanceState.TERMINATING,
        InstanceState.LOST,
    }),
    InstanceState.SUCCEEDED: frozenset({
        InstanceState.TERMINATING,  # 清理
    }),
    InstanceState.FAILED: frozenset({
        InstanceState.TERMINATING,
    }),
    InstanceState.TIMED_OUT: frozenset({
        InstanceState.TERMINATING,
    }),
    InstanceState.TERMINATING: frozenset({
        InstanceState.TERMINATED,
        InstanceState.LOST,         # 清理过程中 Worker 崩溃
    }),
    InstanceState.TERMINATED: frozenset(),  # 终态
    InstanceState.LOST: frozenset({
        InstanceState.TERMINATING,  # 发现丢失后尝试清理
    }),
}

#: 终态集合。
TERMINAL_STATES = frozenset({
    InstanceState.SUCCEEDED,
    InstanceState.FAILED,
    InstanceState.TIMED_OUT,
    InstanceState.TERMINATED,
})

#: 活跃状态集合（非终态、非丢失）。
ACTIVE_STATES = frozenset({
    InstanceState.PENDING,
    InstanceState.PROVISIONING,
    InstanceState.READY,
    InstanceState.RUNNING,
    InstanceState.TERMINATING,
})


class StateTransition(BaseModel):
    """一次状态转换记录。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    from_state: InstanceState
    to_state: InstanceState
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    reason: str = ""
    actor: str = ""  # "worker", "controller", "cleanup_manager"


class SandboxInstance(BaseModel):
    """受管执行实例。

    一个实例对应一次受管执行（通常是一个 Docker 容器）。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # 身份
    instance_id: str = Field(min_length=1, max_length=128)
    environment_id: str = Field(min_length=1, max_length=128)
    environment_version: int = Field(ge=1)

    # 关联
    run_id: str = ""
    attempt_id: str = ""
    job_id: str = ""
    container_id: str = ""  # Docker 容器 ID（provisioning 后填入）
    container_name: str = ""

    # 配置
    resource_profile_id: str = "small"
    security_profile_id: str = "sandbox-strict"
    fencing_token: int = Field(default=0, ge=0)

    # 状态
    state: InstanceState = InstanceState.PENDING
    history: tuple[StateTransition, ...] = ()

    # 时间戳
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_heartbeat_at: datetime | None = None

    # 结果
    exit_code: int | None = None
    failure_reason: str = ""

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    @property
    def is_active(self) -> bool:
        return self.state in ACTIVE_STATES

    @property
    def is_lost(self) -> bool:
        return self.state == InstanceState.LOST

    def transition(self, to_state: InstanceState, *, reason: str = "", actor: str = "") -> SandboxInstance:
        """执行状态转换，返回新实例（不可变）。"""
        allowed = VALID_TRANSITIONS.get(self.state, frozenset())
        if to_state not in allowed:
            raise ValueError(
                f"非法状态转换: {self.state.value} → {to_state.value} "
                f"(允许: {[s.value for s in allowed]})"
            )
        now = datetime.now(UTC)
        transition = StateTransition(
            from_state=self.state,
            to_state=to_state,
            timestamp=now,
            reason=reason,
            actor=actor,
        )
        updates: dict = {
            "state": to_state,
            "history": self.history + (transition,),
        }
        if to_state == InstanceState.RUNNING:
            updates["started_at"] = now
        if to_state in TERMINAL_STATES:
            updates["finished_at"] = now
        return self.model_copy(update=updates)

    def heartbeat(self, *, now: datetime | None = None) -> SandboxInstance:
        """更新心跳时间。"""
        return self.model_copy(update={
            "last_heartbeat_at": now or datetime.now(UTC),
        })

    def with_container(self, container_id: str, container_name: str) -> SandboxInstance:
        """绑定容器身份。"""
        return self.model_copy(update={
            "container_id": container_id,
            "container_name": container_name,
        })

    def with_result(self, exit_code: int, *, failure_reason: str = "") -> SandboxInstance:
        """记录执行结果。"""
        return self.model_copy(update={
            "exit_code": exit_code,
            "failure_reason": failure_reason,
        })


# ---------------------------------------------------------------------------
# 实例工厂
# ---------------------------------------------------------------------------


def create_instance(
    *,
    instance_id: str,
    environment_id: str,
    environment_version: int,
    run_id: str = "",
    attempt_id: str = "",
    job_id: str = "",
    resource_profile_id: str = "small",
    security_profile_id: str = "sandbox-strict",
    fencing_token: int = 0,
) -> SandboxInstance:
    """创建一个新的 Sandbox 实例。"""
    return SandboxInstance(
        instance_id=instance_id,
        environment_id=environment_id,
        environment_version=environment_version,
        run_id=run_id,
        attempt_id=attempt_id,
        job_id=job_id,
        resource_profile_id=resource_profile_id,
        security_profile_id=security_profile_id,
        fencing_token=fencing_token,
    )
