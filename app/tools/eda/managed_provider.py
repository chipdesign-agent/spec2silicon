"""ManagedExecutionProvider：通过 Sandbox Lifecycle 执行任务。

这是 ExecutionProvider 的第三种实现，补全断裂点：
- LocalProvider  → ProcessExecutor（宿主进程）
- RemoteProvider → McpBridgeAdapter（远程 EDA）
- ManagedProvider → SandboxLifecycleManager → HostSandboxController → Docker

Runner 不关心底层是哪种执行方式——统一通过 ExecutionProvider Protocol。
"""
from __future__ import annotations

import contextlib
from pathlib import Path

from app.observability.logging import get_logger
from app.sandbox.instance import InstanceState, SandboxInstance
from app.sandbox.lifecycle import LifecycleError, SandboxLifecycleManager
from app.sandbox.models import MountSpec
from app.tools.eda.execution_provider import (
    ExecutionHandle,
    ExecutionOutputs,
    ExecutionRequest,
    ExecutionState,
    ExecutionStatus,
    ToolProbeResult,
)

logger = get_logger("tools.eda.managed_provider")


class ManagedExecutionProvider:
    """通过 Sandbox Lifecycle 执行任务。

    将 ExecutionRequest 转化为 SandboxInstance，
    通过 LifecycleManager 编排容器生命周期，
    返回 ExecutionOutputs。
    """

    provider_kind = "managed"

    def __init__(
        self,
        lifecycle: SandboxLifecycleManager,
        *,
        default_environment_id: str = "cda-eda-simulation",
        default_resource_profile: str = "small",
        default_security_profile: str = "sandbox-strict",
    ) -> None:
        self._lifecycle = lifecycle
        self._default_env = default_environment_id
        self._default_resource = default_resource_profile
        self._default_security = default_security_profile
        # 缓存实例状态（instance_id → SandboxInstance）
        self._instances: dict[str, SandboxInstance] = {}
        # 缓存探测结果
        self._probe_cache: dict[str, ToolProbeResult] = {}

    def probe_tool(self, tool_name: str) -> ToolProbeResult:
        """探测工具可用性。

        注意：Managed Provider 的探测基于环境声明，不实际执行命令。
        实际可用性在 provision 时由容器内工具链决定；因此结论里的 ``reason``
        会标明这是声明式结论。占位（示例）环境一律 NOT_INSTALLED：
        内置示例的 ``image_digest`` 是全零占位，把它当成“工具可用”等于伪造。
        """
        if tool_name in self._probe_cache:
            return self._probe_cache[tool_name]

        # 查找提供该工具的环境
        from app.sandbox.environment import get_environment_registry
        registry = get_environment_registry()
        envs = registry.find_by_tool(tool_name)

        if not envs:
            result = ToolProbeResult(
                tool_name=tool_name,
                status="NOT_INSTALLED",
                reason=f"没有已注册的环境提供工具: {tool_name}",
            )
        else:
            # 只在**可执行**环境里选：占位（示例）环境即使排在前面也不能当依据。
            active_envs = [e for e in envs if e.status.value == "active"]
            executable = [e for e in active_envs if not e.is_placeholder]
            if not active_envs:
                result = ToolProbeResult(
                    tool_name=tool_name,
                    status="UNSUPPORTED",
                    reason=f"工具 {tool_name} 的环境均未激活",
                )
            elif not executable:
                result = ToolProbeResult(
                    tool_name=tool_name,
                    status="NOT_INSTALLED",
                    reason=(
                        f"提供 {tool_name} 的环境（"
                        + "、".join(e.environment_id for e in active_envs)
                        + "）仍是占位镜像摘要，不能作为工具可用依据"
                    ),
                )
            else:
                active_env = executable[0]
                tool = active_env.toolchain.get_tool(tool_name)
                result = ToolProbeResult(
                    tool_name=tool_name,
                    status="OK",
                    version=tool.version if tool else "",
                    reason=(
                        f"环境 {active_env.environment_id} 声明提供此工具"
                        "（声明式结论，未在容器内实测）"
                    ),
                )

        self._probe_cache[tool_name] = result
        return result

    def submit(self, request: ExecutionRequest) -> ExecutionHandle:
        """提交执行请求，创建受管实例。"""
        # 构造挂载
        mounts: list[MountSpec] = []
        if request.workspace_path:
            mounts.append(MountSpec(
                host_path=request.workspace_path,
                container_path=request.workspace_path,
                read_only=False,
            ))

        # 写入输入文件到工作区
        if request.input_files and request.workspace_path:
            workspace = Path(request.workspace_path)
            workspace.mkdir(parents=True, exist_ok=True)
            for filename, content in request.input_files.items():
                target = workspace / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)

        try:
            # 通过 Lifecycle Manager 创建实例
            instance = self._lifecycle.provision(
                environment_id=self._default_env,
                run_id=request.run_id,
                job_id=f"{request.run_id}-{request.tool_name}",
                resource_profile_id=self._default_resource,
                security_profile_id=self._default_security,
                fencing_token=1,  # TODO: 从调度层获取真实 fencing token
                argv=(request.command_key, *request.argv_positionals),
                mounts=tuple(mounts),
                workdir=request.workspace_path or "/",
            )

            # 启动实例
            instance = self._lifecycle.start(instance.instance_id)
            self._instances[instance.instance_id] = instance

            return ExecutionHandle(
                provider_kind="managed",
                job_id=instance.instance_id,
                tool_name=request.tool_name,
                workspace_path=request.workspace_path,
            )

        except LifecycleError as exc:
            # 创建失败，返回一个失败的 handle
            error_id = f"managed-error-{request.run_id}"
            logger.warning("受管实例创建失败", extra={"error": str(exc)})
            return ExecutionHandle(
                provider_kind="managed",
                job_id=error_id,
                tool_name=request.tool_name,
                workspace_path=request.workspace_path,
            )

    def query(self, handle: ExecutionHandle) -> ExecutionStatus:
        """查询实例状态。"""
        instance = self._lifecycle.get_instance(handle.job_id)

        if instance is None:
            return ExecutionStatus(
                handle=handle,
                state=ExecutionState.FAILED,
                detail=f"实例不存在: {handle.job_id}",
            )

        # 映射 InstanceState → ExecutionState
        state_map = {
            InstanceState.PENDING: ExecutionState.PENDING,
            InstanceState.PROVISIONING: ExecutionState.PENDING,
            InstanceState.READY: ExecutionState.PENDING,
            InstanceState.RUNNING: ExecutionState.RUNNING,
            InstanceState.SUCCEEDED: ExecutionState.COMPLETED,
            InstanceState.FAILED: ExecutionState.FAILED,
            InstanceState.TIMED_OUT: ExecutionState.TIMEOUT,
            InstanceState.TERMINATING: ExecutionState.RUNNING,
            InstanceState.TERMINATED: ExecutionState.COMPLETED,
            InstanceState.LOST: ExecutionState.FAILED,
        }

        exec_state = state_map.get(instance.state, ExecutionState.FAILED)
        return ExecutionStatus(
            handle=handle,
            state=exec_state,
            exit_code=instance.exit_code,
            detail=instance.failure_reason or f"state={instance.state.value}",
        )

    def cancel(self, handle: ExecutionHandle) -> bool:
        """取消实例。"""
        try:
            self._lifecycle.terminate(
                handle.job_id,
                reason="用户取消",
            )
            return True
        except LifecycleError:
            return False

    def collect(self, handle: ExecutionHandle) -> ExecutionOutputs:
        """收集实例产物。"""
        instance = self._lifecycle.get_instance(handle.job_id)

        if instance is None:
            return ExecutionOutputs(
                handle=handle,
                state=ExecutionState.FAILED,
                detail=f"实例不存在: {handle.job_id}",
            )

        # 读取工作区文件
        files: dict[str, bytes] = {}
        if handle.workspace_path:
            workspace = Path(handle.workspace_path)
            if workspace.is_dir():
                for path in workspace.iterdir():
                    if path.is_file() and path.stat().st_size > 0:
                        # 读不动的文件直接忽略，不抹掉整个产物集合
                        with contextlib.suppress(OSError, PermissionError):
                            files[path.name] = path.read_bytes()

        # 映射状态
        if instance.state == InstanceState.SUCCEEDED:
            state = ExecutionState.COMPLETED
        elif instance.state == InstanceState.TIMED_OUT:
            state = ExecutionState.TIMEOUT
        elif instance.state in (InstanceState.FAILED, InstanceState.LOST):
            state = ExecutionState.FAILED
        else:
            state = ExecutionState.RUNNING

        # 终止实例（清理容器）；清理失败不改写已取得的执行结论
        if instance.is_active or instance.state == InstanceState.SUCCEEDED:
            with contextlib.suppress(LifecycleError):
                self._lifecycle.terminate(handle.job_id, reason="执行完成，清理资源")

        return ExecutionOutputs(
            handle=handle,
            state=state,
            files=files,
            exit_code=instance.exit_code,
            combined_output=instance.failure_reason or "",
        )
