"""Sandbox 生命周期管理器：编排实例从创建到销毁的完整过程。

职责：
- 根据 ExecutionRequest + Environment 创建 SandboxInstance
- 调用 HostSandboxController 执行容器操作
- 管理状态转换
- 管理心跳和租约
- 编排清理

不直接操作 Docker——所有容器操作通过 HostSandboxController。
不直接处理业务逻辑——那是 Runner 的职责。
"""
from __future__ import annotations

import uuid

from app.errors import ConfigurationError
from app.observability.logging import get_logger
from app.sandbox.controller import HostSandboxController
from app.sandbox.environment import (
    BUILTIN_RESOURCE_PROFILES,
    BUILTIN_SECURITY_PROFILES,
    get_environment_registry,
    require_executable_environment,
)
from app.sandbox.instance import (
    InstanceState,
    SandboxInstance,
    create_instance,
)
from app.sandbox.models import ContainerSpec, MountSpec
from app.storage.artifact_store import ArtifactStore

logger = get_logger("sandbox.lifecycle")


class LifecycleError(Exception):
    """生命周期管理异常。"""
    pass


class SandboxLifecycleManager:
    """Sandbox 实例生命周期管理器。

    编排：PENDING → PROVISIONING → READY → RUNNING → (SUCCEEDED|FAILED|TIMED_OUT) → TERMINATING → TERMINATED
    """

    def __init__(
        self,
        controller: HostSandboxController,
        store: ArtifactStore | None = None,
    ) -> None:
        self._controller = controller
        self._store = store
        # 内存实例存储（生产环境应替换为 MySQL）
        self._instances: dict[str, SandboxInstance] = {}

    # ------------------------------------------------------------------
    # 实例管理
    # ------------------------------------------------------------------

    def get_instance(self, instance_id: str) -> SandboxInstance | None:
        return self._instances.get(instance_id)

    def list_active(self) -> list[SandboxInstance]:
        return [inst for inst in self._instances.values() if inst.is_active]

    def list_lost(self) -> list[SandboxInstance]:
        return [inst for inst in self._instances.values() if inst.is_lost]

    # ------------------------------------------------------------------
    # 生命周期编排
    # ------------------------------------------------------------------

    def provision(
        self,
        *,
        environment_id: str,
        run_id: str = "",
        attempt_id: str = "",
        job_id: str = "",
        resource_profile_id: str = "small",
        security_profile_id: str = "sandbox-strict",
        fencing_token: int = 0,
        argv: tuple[str, ...] = (),
        mounts: tuple[MountSpec, ...] = (),
        workdir: str = "/",
    ) -> SandboxInstance:
        """创建并配置一个新的执行实例。

        PENDING → PROVISIONING → READY
        """
        # 查找环境
        registry = get_environment_registry()
        env = registry.get_active(environment_id)
        if env is None:
            raise LifecycleError(f"环境不可用: {environment_id}")
        # 占位/非活跃环境不得进入执行路径：内置示例的 image_digest 是全零占位。
        try:
            require_executable_environment(env)
        except ConfigurationError as exc:
            raise LifecycleError(f"环境不可执行: {environment_id}（{exc}）") from exc

        # 查找资源档案
        resource = BUILTIN_RESOURCE_PROFILES.get(resource_profile_id)
        if resource is None:
            raise LifecycleError(f"资源档案不存在: {resource_profile_id}")

        # 查找安全档案
        security = BUILTIN_SECURITY_PROFILES.get(security_profile_id)
        if security is None:
            raise LifecycleError(f"安全档案不存在: {security_profile_id}")

        # 创建实例
        instance_id = f"sandbox-{uuid.uuid4().hex[:16]}"
        # ContainerSpec 要求 job_id 为 32 位 hex，fencing_token >= 1
        container_job_id = uuid.uuid4().hex
        effective_fencing = max(fencing_token, 1)
        instance = create_instance(
            instance_id=instance_id,
            environment_id=environment_id,
            environment_version=env.version,
            run_id=run_id,
            attempt_id=attempt_id,
            job_id=job_id,
            resource_profile_id=resource_profile_id,
            security_profile_id=security_profile_id,
            fencing_token=effective_fencing,
        )

        # PENDING → PROVISIONING
        instance = instance.transition(
            InstanceState.PROVISIONING,
            reason="开始配置执行环境",
            actor="lifecycle_manager",
        )
        self._instances[instance_id] = instance

        try:
            # 解析镜像
            resolved = self._controller.resolve_image(env.pinned_reference, pull=False)

            # 构造容器规格
            spec = ContainerSpec(
                job_id=container_job_id,
                attempt=int(attempt_id) if attempt_id and attempt_id.isdigit() else 1,
                fencing_token=effective_fencing,
                tenant="",
                project="",
                workspace="",
                subject="sandbox",
                owner="lifecycle_manager",
                image=resolved.reference,
                argv=argv,
                mounts=mounts,
                cpus=int(resource.cpus),
                memory_mib=resource.memory_mib,
                pids_limit=resource.pids_limit,
                workdir=workdir,
            )

            # 创建容器
            ref = self._controller.create(spec, image=resolved)

            # PROVISIONING → READY
            instance = instance.with_container(ref.container_id, ref.name)
            instance = instance.transition(
                InstanceState.READY,
                reason=f"容器已创建: {ref.container_id[:12]}",
                actor="lifecycle_manager",
            )
            self._instances[instance_id] = instance

        except Exception as exc:
            # PROVISIONING → FAILED
            instance = instance.transition(
                InstanceState.FAILED,
                reason=f"配置失败: {exc}",
                actor="lifecycle_manager",
            )
            instance = instance.with_result(exit_code=-1, failure_reason=str(exc))
            self._instances[instance_id] = instance
            raise LifecycleError(f"实例配置失败: {exc}") from exc

        return instance

    def start(self, instance_id: str) -> SandboxInstance:
        """启动实例。

        READY → RUNNING
        """
        instance = self._require_instance(instance_id)
        if instance.state != InstanceState.READY:
            raise LifecycleError(
                f"只有 READY 实例可以启动，当前状态: {instance.state.value}"
            )
        if not instance.container_id:
            raise LifecycleError("实例未绑定容器")

        try:
            from app.sandbox.models import ContainerRef
            ref = ContainerRef(
                container_id=instance.container_id,
                name=instance.container_name,
                image="",
            )
            self._controller.start(ref)

            # READY → RUNNING
            instance = instance.transition(
                InstanceState.RUNNING,
                reason="容器已启动",
                actor="lifecycle_manager",
            )
            self._instances[instance_id] = instance

        except Exception as exc:
            instance = instance.transition(
                InstanceState.FAILED,
                reason=f"启动失败: {exc}",
                actor="lifecycle_manager",
            )
            instance = instance.with_result(exit_code=-1, failure_reason=str(exc))
            self._instances[instance_id] = instance
            raise LifecycleError(f"实例启动失败: {exc}") from exc

        return instance

    def complete(
        self,
        instance_id: str,
        *,
        exit_code: int,
        timed_out: bool = False,
        failure_reason: str = "",
    ) -> SandboxInstance:
        """标记实例执行完成。

        RUNNING → SUCCEEDED | FAILED | TIMED_OUT
        """
        instance = self._require_instance(instance_id)
        if instance.state != InstanceState.RUNNING:
            raise LifecycleError(
                f"只有 RUNNING 实例可以完成，当前状态: {instance.state.value}"
            )

        if timed_out:
            target_state = InstanceState.TIMED_OUT
        elif exit_code == 0:
            target_state = InstanceState.SUCCEEDED
        else:
            target_state = InstanceState.FAILED

        instance = instance.with_result(exit_code, failure_reason=failure_reason)
        instance = instance.transition(
            target_state,
            reason=f"执行完成 exit_code={exit_code}" + (f" timed_out={timed_out}" if timed_out else ""),
            actor="lifecycle_manager",
        )
        self._instances[instance_id] = instance
        return instance

    def terminate(self, instance_id: str, *, reason: str = "") -> SandboxInstance:
        """终止实例。

        任何活跃状态 → TERMINATING → TERMINATED
        """
        instance = self._require_instance(instance_id)
        if instance.is_terminal:
            return instance  # 已经终态，幂等

        if not instance.is_active and not instance.is_lost:
            raise LifecycleError(
                f"实例不在可终止状态: {instance.state.value}"
            )

        # → TERMINATING
        instance = instance.transition(
            InstanceState.TERMINATING,
            reason=reason or "请求终止",
            actor="lifecycle_manager",
        )
        self._instances[instance_id] = instance

        # 尝试停止容器
        if instance.container_id:
            try:
                from app.sandbox.models import ContainerRef
                ref = ContainerRef(
                    container_id=instance.container_id,
                    name=instance.container_name,
                    image="",
                )
                self._controller.stop(ref)
            except Exception as exc:
                logger.warning("终止容器失败", extra={"instance": instance_id, "error": str(exc)})

        # → TERMINATED
        instance = instance.transition(
            InstanceState.TERMINATED,
            reason="已终止",
            actor="lifecycle_manager",
        )
        self._instances[instance_id] = instance
        return instance

    def mark_lost(self, instance_id: str, *, reason: str = "") -> SandboxInstance:
        """标记实例为丢失（心跳超时/Worker 崩溃）。"""
        instance = self._require_instance(instance_id)
        if instance.is_terminal:
            return instance

        instance = instance.transition(
            InstanceState.LOST,
            reason=reason or "心跳丢失",
            actor="lifecycle_manager",
        )
        self._instances[instance_id] = instance
        return instance

    def heartbeat(self, instance_id: str) -> SandboxInstance:
        """更新实例心跳。"""
        instance = self._require_instance(instance_id)
        instance = instance.heartbeat()
        self._instances[instance_id] = instance
        return instance

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _require_instance(self, instance_id: str) -> SandboxInstance:
        instance = self._instances.get(instance_id)
        if instance is None:
            raise LifecycleError(f"实例不存在: {instance_id}")
        return instance
