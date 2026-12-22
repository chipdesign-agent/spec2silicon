"""Execution Orchestrator：全链路编排器。

将 Environment / Lifecycle / Lease / Provider / ArtifactStore 串联为统一执行流程。

流程：
1. 接收执行请求（ExecutionRequest + 所需 Capability）
2. 从 Environment Registry 选择匹配环境
3. 通过 LifecycleManager 创建 SandboxInstance
4. 通过 SandboxLeaseStore 获取租约 + Fencing Token
5. 通过 ManagedExecutionProvider 执行
6. Fencing 校验后收集结果
7. 写入 ArtifactStore
8. 释放租约 + 终止实例

这是所有新组件的汇聚点。Worker 通过此编排器执行受管任务。
"""
from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.observability.logging import get_logger
from app.sandbox.cleanup import CleanupManager
from app.sandbox.environment import (
    ExecutionEnvironment,
    get_environment_registry,
    require_executable_environment,
)
from app.sandbox.leases import SandboxLease, SandboxLeaseStore
from app.sandbox.lifecycle import SandboxLifecycleManager
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.execution_provider import (
    ExecutionHandle,
    ExecutionOutputs,
    ExecutionRequest,
    ExecutionState,
)
from app.tools.eda.managed_provider import ManagedExecutionProvider

logger = get_logger("sandbox.orchestrator")


# ---------------------------------------------------------------------------
# 模型
# ---------------------------------------------------------------------------


class OrchestratorError(Exception):
    """编排器异常。"""
    pass


class ExecutionContract(BaseModel):
    """执行契约：Agent 提交的完整执行请求。

    这是 Runner 和 Worker 之间的接口契约。
    Agent 只需要填写此契约，执行基础设施负责其余一切。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # 身份
    contract_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    run_id: str
    design_id: str = ""
    revision_id: str = ""

    # 执行需求
    required_capability: str          # 需要的 Capability（如 "yosys", "openroad"）
    tool_name: str                    # 具体工具名
    command_key: str                  # 白名单命令 key
    input_files: dict[str, bytes] = Field(default_factory=dict)
    argv_positionals: tuple[str, ...] = ()
    timeout_s: float = 600.0
    workspace_path: str = ""

    # 资源偏好（可选，不指定则用环境默认）
    preferred_resource_profile: str = ""
    preferred_security_profile: str = ""

    # 环境偏好（可选，不指定则自动选择）
    preferred_environment_id: str = ""


class ExecutionResult(BaseModel):
    """执行结果：编排器返回给调用方的完整结论。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    contract_id: str
    run_id: str
    status: ExecutionState
    instance_id: str = ""
    environment_id: str = ""
    fencing_token: int = 0
    exit_code: int | None = None
    output_files: dict[str, ArtifactRef] = Field(default_factory=dict)
    error_detail: str = ""
    started_at: datetime | None = None
    finished_at: datetime | None = None


# ---------------------------------------------------------------------------
# 编排器
# ---------------------------------------------------------------------------


class ExecutionOrchestrator:
    """执行编排器：串联 Environment → Lifecycle → Lease → Provider → Artifact。"""

    def __init__(
        self,
        lifecycle: SandboxLifecycleManager,
        lease_store: SandboxLeaseStore,
        artifact_store: ArtifactStore,
        cleanup: CleanupManager | None = None,
        *,
        worker_id: str = "default-worker",
    ) -> None:
        self._lifecycle = lifecycle
        self._lease_store = lease_store
        self._artifact_store = artifact_store
        self._cleanup = cleanup
        self._worker_id = worker_id

    def execute(self, contract: ExecutionContract) -> ExecutionResult:
        """执行完整流程：环境选择 → 实例创建 → 租约获取 → 执行 → 结果收集。"""

        started_at = datetime.now(UTC)
        logger.info(
            "编排器开始执行",
            extra={"contract": contract.contract_id, "capability": contract.required_capability},
        )

        # 1. 选择环境
        env = self._select_environment(contract)
        logger.info("选择执行环境", extra={"environment": env.environment_id})

        # 2. 创建实例
        instance = self._lifecycle.provision(
            environment_id=env.environment_id,
            run_id=contract.run_id,
            job_id=contract.contract_id,
            resource_profile_id=contract.preferred_resource_profile or env.resource_profile_id,
            security_profile_id=contract.preferred_security_profile or env.security_profile_id,
            fencing_token=1,  # 简化：实际应从调度层获取单调递增 token
            argv=(contract.command_key, *contract.argv_positionals),
            workdir=contract.workspace_path or "/",
        )
        logger.info("实例已创建", extra={"instance": instance.instance_id})

        # 3. 获取租约
        lease = self._lease_store.acquire(
            instance_id=instance.instance_id,
            worker_id=self._worker_id,
            fencing_token=instance.fencing_token,
        )
        logger.info("租约已获取", extra={"lease": lease.lease_id, "fencing": lease.fencing_token})

        try:
            # 4. 启动实例
            instance = self._lifecycle.start(instance.instance_id)

            # 5. 创建 ManagedProvider 并执行
            provider = ManagedExecutionProvider(
                self._lifecycle,
                default_environment_id=env.environment_id,
                default_resource_profile=instance.resource_profile_id,
                default_security_profile=instance.security_profile_id,
            )

            exec_request = ExecutionRequest(
                run_id=contract.run_id,
                tool_name=contract.tool_name,
                command_key=contract.command_key,
                input_files=contract.input_files,
                argv_positionals=contract.argv_positionals,
                timeout_s=contract.timeout_s,
                workspace_path=contract.workspace_path,
                design_id=contract.design_id,
                top_module="",
                input_digest="",
            )

            handle = provider.submit(exec_request)

            # 6. 等待执行完成（轮询）
            outputs = self._wait_and_collect(provider, handle, lease, contract.timeout_s)

            # 7. Fencing 校验 + 结果归档
            output_refs = self._persist_outputs(outputs, contract, lease)

            # 8. 标记结果已提交
            self._lease_store.mark_result_submitted(
                instance_id=instance.instance_id,
                fencing_token=lease.fencing_token,
            )

            finished_at = datetime.now(UTC)
            logger.info(
                "执行完成",
                extra={
                    "contract": contract.contract_id,
                    "status": outputs.state.value,
                    "files": len(output_refs),
                },
            )

            return ExecutionResult(
                contract_id=contract.contract_id,
                run_id=contract.run_id,
                status=outputs.state,
                instance_id=instance.instance_id,
                environment_id=env.environment_id,
                fencing_token=lease.fencing_token,
                exit_code=outputs.exit_code,
                output_files=output_refs,
                started_at=started_at,
                finished_at=finished_at,
            )

        except Exception as exc:
            # 异常路径：终止实例 + 撤销租约（尽力清理，不再叠加异常）
            logger.error("执行失败", extra={"error": str(exc), "contract": contract.contract_id})
            with contextlib.suppress(Exception):
                self._lifecycle.terminate(instance.instance_id, reason=f"执行异常: {exc}")
            with contextlib.suppress(Exception):
                self._lease_store.revoke(instance.instance_id, reason=str(exc))

            return ExecutionResult(
                contract_id=contract.contract_id,
                run_id=contract.run_id,
                status=ExecutionState.FAILED,
                instance_id=instance.instance_id,
                environment_id=env.environment_id,
                fencing_token=lease.fencing_token,
                error_detail=str(exc),
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )

        finally:
            # 确保租约释放
            with contextlib.suppress(Exception):
                self._lease_store.release(lease.lease_id, worker_id=self._worker_id)

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _select_environment(self, contract: ExecutionContract) -> ExecutionEnvironment:
        """选择执行环境。"""
        registry = get_environment_registry()

        # 优先使用指定环境
        if contract.preferred_environment_id:
            env = registry.get(contract.preferred_environment_id)
            if env is None:
                raise OrchestratorError(
                    f"指定环境不可用: {contract.preferred_environment_id}"
                )
            return self._require_executable(env)

        # 按 Capability 查找
        envs = registry.find_by_capability(contract.required_capability)
        if not envs:
            # 按工具名查找
            envs = registry.find_by_tool(contract.tool_name)
        if not envs:
            raise OrchestratorError(
                f"没有可用环境提供 Capability={contract.required_capability} "
                f"或 Tool={contract.tool_name}"
            )
        return self._require_executable(envs[0])

    @staticmethod
    def _require_executable(env: ExecutionEnvironment) -> ExecutionEnvironment:
        """占位或非活跃环境不得进入执行路径：内置示例的 image_digest 是全零占位。"""
        try:
            require_executable_environment(env)
        except ConfigurationError as exc:
            raise OrchestratorError(f"环境不可执行: {env.environment_id}（{exc}）") from exc
        return env

    def _wait_and_collect(
        self,
        provider: ManagedExecutionProvider,
        handle: ExecutionHandle,
        lease: SandboxLease,
        timeout_s: float,
    ) -> ExecutionOutputs:
        """等待执行完成并收集产物。"""
        import time
        deadline = time.monotonic() + timeout_s

        while time.monotonic() < deadline:
            status = provider.query(handle)

            # 心跳续期
            try:
                self._lease_store.heartbeat(
                    lease.lease_id, worker_id=self._worker_id,
                )
            except Exception:
                logger.warning("心跳续期失败", extra={"lease": lease.lease_id})

            if status.state in (
                ExecutionState.COMPLETED,
                ExecutionState.FAILED,
                ExecutionState.TIMEOUT,
                ExecutionState.NOT_INSTALLED,
            ):
                return provider.collect(handle)

            time.sleep(2)

        # 超时
        provider.cancel(handle)
        return ExecutionOutputs(
            handle=handle,
            state=ExecutionState.TIMEOUT,
            detail="执行超时",
        )

    def _persist_outputs(
        self,
        outputs: ExecutionOutputs,
        contract: ExecutionContract,
        lease: SandboxLease,
    ) -> dict[str, ArtifactRef]:
        """将输出文件持久化到 ArtifactStore。"""
        refs: dict[str, ArtifactRef] = {}

        for filename, content in outputs.files.items():
            try:
                ref = self._artifact_store.put_bytes(
                    run_id=contract.run_id,
                    name=f"output_{filename}",
                    data=content,
                    kind=ArtifactKind.REPORT,
                    media_type="application/octet-stream",
                    filename=filename,
                )
                refs[filename] = ref
            except Exception as exc:
                logger.warning(
                    "产物持久化失败",
                    extra={"file": filename, "error": str(exc)},
                )

        return refs
