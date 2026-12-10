"""统一执行接口：ExecutionProvider Protocol + Local / Remote 实现。

设计原则：
- Runner 只通过 ExecutionProvider 与执行环境交互
- LocalProvider 内部使用 ProcessExecutor（白名单命令）
- RemoteProvider 内部使用 McpBridgeAdapter（MCP 桥）
- 产物以原始字节返回，由 Runner 决定如何归档到 ArtifactStore
- 不替换 ProcessExecutor 或 McpBridgeAdapter，只在上层提供统一抽象
"""
from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from app.models.execution import ExecutionResult
from app.observability.logging import get_logger
from app.runtime.process import ProcessExecutor
from app.tools.eda.probe import ProbeItem, probe_tool

logger = get_logger("tools.eda.execution_provider")


# ---------------------------------------------------------------------------
# 核心模型
# ---------------------------------------------------------------------------


class ExecutionState(StrEnum):
    """执行状态。"""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    NOT_INSTALLED = "not_installed"
    LICENSE_UNAVAILABLE = "license_unavailable"
    UNSUPPORTED = "unsupported"
    TIMEOUT = "timeout"


class ToolProbeResult(BaseModel):
    """工具探测结果（统一封装 probe.py 的 ProbeItem）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tool_name: str
    status: str  # "OK" | "NOT_INSTALLED" | "UNSUPPORTED"
    version: str = ""
    raw_output: str = ""
    reason: str = ""

    @property
    def is_available(self) -> bool:
        return self.status == "OK"

    @classmethod
    def from_probe_item(cls, tool_name: str, item: ProbeItem) -> ToolProbeResult:
        version = ""
        if item.execution and item.execution.exit_code == 0:
            import re
            match = re.search(r"\d+\.\d+(?:\.\d+)?", item.raw_output or "")
            if match:
                version = match.group(0)
        return cls(
            tool_name=tool_name,
            status=item.status,
            version=version,
            raw_output=item.raw_output,
            reason=item.reason,
        )


class ExecutionRequest(BaseModel):
    """一次执行请求：输入文件 + 工具命令 + 约束。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    tool_name: str = Field(min_length=1, max_length=64)
    command_key: str = Field(min_length=1, max_length=128)
    input_files: dict[str, bytes] = Field(default_factory=dict)
    argv_positionals: tuple[str, ...] = ()
    timeout_s: float = Field(default=600.0, gt=0, le=7200)
    # 远程执行身份（可选）
    design_id: str = ""
    top_module: str = ""
    input_digest: str = ""
    # 工作区路径（LocalProvider 使用）
    workspace_path: str = ""


class ExecutionHandle(BaseModel):
    """执行句柄：submit 返回，后续 query/cancel/collect 都用它。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider_kind: str
    job_id: str
    tool_name: str
    submitted_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # 本地执行结果缓存（submit 时已完成的同步执行）
    _local_result: ExecutionResult | None = None
    # 本地工作区路径（collect 时需要）
    workspace_path: str = ""


class ExecutionStatus(BaseModel):
    """执行状态查询结果。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    handle: ExecutionHandle
    state: ExecutionState
    exit_code: int | None = None
    timed_out: bool = False
    detail: str = ""


class ExecutionOutputs(BaseModel):
    """执行产物收集结果。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    handle: ExecutionHandle
    state: ExecutionState
    files: dict[str, bytes] = Field(default_factory=dict)
    exit_code: int | None = None
    combined_output: str = ""


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class ExecutionProvider(Protocol):
    """统一执行接口：Runner 通过此接口提交任务、查询状态、收集产物。"""

    provider_kind: str

    def probe_tool(self, tool_name: str) -> ToolProbeResult:
        """探测工具可用性。"""
        ...

    def submit(self, request: ExecutionRequest) -> ExecutionHandle:
        """提交执行请求，返回句柄。"""
        ...

    def query(self, handle: ExecutionHandle) -> ExecutionStatus:
        """查询执行状态。"""
        ...

    def cancel(self, handle: ExecutionHandle) -> bool:
        """尝试取消执行。"""
        ...

    def collect(self, handle: ExecutionHandle) -> ExecutionOutputs:
        """收集执行产物。"""
        ...


# ---------------------------------------------------------------------------
# LocalExecutionProvider
# ---------------------------------------------------------------------------


class LocalExecutionProvider:
    """本地执行：通过 ProcessExecutor 跑白名单命令。

    执行是同步的：submit 时即执行完毕，query 直接返回终态。
    """

    provider_kind = "local"

    def __init__(self, executor: ProcessExecutor) -> None:
        self._executor = executor
        # 缓存已完成的执行结果（job_id → ExecutionResult）
        self._results: dict[str, ExecutionResult] = {}
        # 缓存工作区路径（job_id → workspace_path）
        self._workspace_paths: dict[str, str] = {}

    def probe_tool(self, tool_name: str) -> ToolProbeResult:
        item = probe_tool(self._executor, tool_name)
        return ToolProbeResult.from_probe_item(tool_name, item)

    def submit(self, request: ExecutionRequest) -> ExecutionHandle:
        # 将输入文件写入工作区
        workspace_path = Path(request.workspace_path) if request.workspace_path else self._executor.cwd
        for filename, content in request.input_files.items():
            target = workspace_path / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("wb") as f:
                f.write(content)

        # 同步执行
        try:
            result = self._executor.run(
                request.command_key,
                positionals=request.argv_positionals,
                timeout_s=request.timeout_s,
            )
        except Exception as exc:
            # 工具缺失等异常：创建一个假的失败结果
            result = ExecutionResult(
                command_key=request.command_key,
                argv=(request.command_key, *request.argv_positionals),
                exit_code=127,
                stderr=str(exc),
                duration_s=0.0,
                cwd=str(workspace_path),
            )

        job_id = f"local-{request.run_id}-{request.tool_name}"
        self._results[job_id] = result
        self._workspace_paths[job_id] = str(workspace_path)

        return ExecutionHandle(
            provider_kind="local",
            job_id=job_id,
            tool_name=request.tool_name,
            workspace_path=str(workspace_path),
        )

    def query(self, handle: ExecutionHandle) -> ExecutionStatus:
        result = self._results.get(handle.job_id)
        if result is None:
            return ExecutionStatus(
                handle=handle,
                state=ExecutionState.FAILED,
                detail="本地执行结果已丢失",
            )

        if result.timed_out:
            state = ExecutionState.TIMEOUT
        elif result.exit_code == 0:
            state = ExecutionState.COMPLETED
        elif result.exit_code == 127:
            state = ExecutionState.NOT_INSTALLED
        else:
            state = ExecutionState.FAILED

        return ExecutionStatus(
            handle=handle,
            state=state,
            exit_code=result.exit_code,
            timed_out=result.timed_out,
            detail=result.stderr[:500] if result.stderr else "",
        )

    def cancel(self, handle: ExecutionHandle) -> bool:
        # 本地同步执行无法取消
        return False

    def collect(self, handle: ExecutionHandle) -> ExecutionOutputs:
        result = self._results.get(handle.job_id)
        if result is None:
            return ExecutionOutputs(
                handle=handle,
                state=ExecutionState.FAILED,
                detail="本地执行结果已丢失",
            )

        # 读取工作区中的输出文件
        workspace_path = Path(self._workspace_paths.get(handle.job_id, handle.workspace_path))
        files: dict[str, bytes] = {}
        if workspace_path.is_dir():
            for path in workspace_path.iterdir():
                if path.is_file() and path.stat().st_size > 0:
                    # 读不动的文件（权限/竞态）直接忽略，不影响其余产物
                    with contextlib.suppress(OSError, PermissionError):
                        files[path.name] = path.read_bytes()

        state = ExecutionState.COMPLETED if result.exit_code == 0 else ExecutionState.FAILED
        if result.timed_out:
            state = ExecutionState.TIMEOUT

        return ExecutionOutputs(
            handle=handle,
            state=state,
            files=files,
            exit_code=result.exit_code,
            combined_output=result.stdout + result.stderr,
        )


# ---------------------------------------------------------------------------
# RemoteExecutionProvider
# ---------------------------------------------------------------------------


class RemoteExecutionProvider:
    """远程执行：通过 McpBridgeAdapter 走 MCP 桥。

    执行是异步的：submit 返回句柄后，需要 poll query 直到完成。
    """

    provider_kind = "remote"

    def __init__(self, bridge: object, ctx: object) -> None:
        """
        Args:
            bridge: McpBridgeAdapter 实例
            ctx: ProviderContext 实例
        """
        self._bridge = bridge
        self._ctx = ctx
        # 缓存远程 job 信息
        self._jobs: dict[str, dict] = {}

    def probe_tool(self, tool_name: str) -> ToolProbeResult:
        """通过远程 discover 探测工具。"""
        # 远程探测需要异步，这里提供同步包装
        # 实际使用中应由 Runner 在初始化阶段调用
        return ToolProbeResult(
            tool_name=tool_name,
            status="UNSUPPORTED",
            reason="远程探测需要异步调用，请通过 bridge.discover() 执行",
        )

    def submit(self, request: ExecutionRequest) -> ExecutionHandle:
        """通过 MCP 桥提交远程执行。"""
        from app.tools.eda.remote_adapter import SubmitRequest

        submit_req = SubmitRequest(
            design=request.design_id or request.run_id,
            top=request.top_module or "top",
            entry_file=request.argv_positionals[0] if request.argv_positionals else "input",
            files=tuple(
                (name, "inline") for name in request.input_files
            ),
            bundle_digest=request.input_digest or "sha256:" + "0" * 64,
            verification_digest="sha256:" + "0" * 64,
            input_digest=request.input_digest or "sha256:" + "0" * 64,
            attempt_identity="sha256:" + "0" * 64,
            fencing_token=1,
            idempotency_key=f"{request.run_id}-{request.tool_name}",
            timeout_s=request.timeout_s,
        )

        try:
            result = self._bridge.submit(self._ctx, submit_req)
        except Exception as exc:
            job_id = f"remote-error-{request.run_id}"
            self._jobs[job_id] = {"error": str(exc), "status": "failed"}
            return ExecutionHandle(
                provider_kind="remote",
                job_id=job_id,
                tool_name=request.tool_name,
            )

        if result.remote_job_id is None:
            job_id = f"remote-rejected-{request.run_id}"
            self._jobs[job_id] = {
                "error": result.detail,
                "status": result.status.value,
            }
            return ExecutionHandle(
                provider_kind="remote",
                job_id=job_id,
                tool_name=request.tool_name,
            )

        job_id = result.remote_job_id
        self._jobs[job_id] = {
            "status": "submitted",
            "adapter_status": result.status.value,
            "detail": result.detail,
        }
        return ExecutionHandle(
            provider_kind="remote",
            job_id=job_id,
            tool_name=request.tool_name,
        )

    def query(self, handle: ExecutionHandle) -> ExecutionStatus:
        """查询远程执行状态。"""
        job_info = self._jobs.get(handle.job_id, {})

        if "error" in job_info:
            return ExecutionStatus(
                handle=handle,
                state=ExecutionState.FAILED,
                detail=job_info["error"],
            )

        try:
            result = self._bridge.query(self._ctx, handle.job_id)
        except Exception as exc:
            return ExecutionStatus(
                handle=handle,
                state=ExecutionState.FAILED,
                detail=f"远程查询失败: {exc}",
            )

        state_map = {
            "queued": ExecutionState.PENDING,
            "running": ExecutionState.RUNNING,
            "succeeded": ExecutionState.COMPLETED,
            "failed": ExecutionState.FAILED,
            "canceled": ExecutionState.CANCELLED,
            "unknown": ExecutionState.RUNNING,
        }
        state = state_map.get(result.state, ExecutionState.RUNNING)

        return ExecutionStatus(
            handle=handle,
            state=state,
            exit_code=result.exit_code,
            detail=result.detail,
        )

    def cancel(self, handle: ExecutionHandle) -> bool:
        """取消远程执行。"""
        try:
            result = self._bridge.cancel(self._ctx, handle.job_id)
            return result.cancelled
        except Exception:
            return False

    def collect(self, handle: ExecutionHandle) -> ExecutionOutputs:
        """收集远程产物。"""
        try:
            result = self._bridge.collect(self._ctx, handle.job_id)
        except Exception as exc:
            return ExecutionOutputs(
                handle=handle,
                state=ExecutionState.FAILED,
                detail=f"远程收集失败: {exc}",
            )

        files: dict[str, bytes] = {}
        for remote_file in result.files:
            files[remote_file.name] = remote_file.content.encode("utf-8")

        return ExecutionOutputs(
            handle=handle,
            state=ExecutionState.COMPLETED,
            files=files,
        )


# ---------------------------------------------------------------------------
# Provider 选择
# ---------------------------------------------------------------------------


def resolve_provider(
    executor: ProcessExecutor,
    *,
    bridge: object | None = None,
    ctx: object | None = None,
) -> ExecutionProvider:
    """根据配置选择执行 Provider。

    如果提供了 bridge + ctx，使用远程执行；否则使用本地执行。
    """
    if bridge is not None and ctx is not None:
        return RemoteExecutionProvider(bridge, ctx)
    return LocalExecutionProvider(executor)
