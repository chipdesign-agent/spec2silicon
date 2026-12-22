"""Execution provider contracts.

Local execution uses the managed process executor. Remote execution must use
RemoteExecutionService so attempt fencing, durable receipts, and evidence
publication remain attributable.
"""
from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from app.errors import UnsupportedToolError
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
    """Disabled legacy facade; remote jobs require durable attempt evidence."""

    provider_kind = "remote"

    def __init__(self, bridge: object, ctx: object) -> None:
        del bridge, ctx
        raise UnsupportedToolError(
            "Legacy remote execution cannot preserve attempt fencing or verify published evidence; "
            "use RemoteExecutionService"
        )


# ---------------------------------------------------------------------------
# Provider selection
# ---------------------------------------------------------------------------


def resolve_provider(
    executor: ProcessExecutor,
    *,
    bridge: object | None = None,
    ctx: object | None = None,
) -> ExecutionProvider:
    """Resolve local execution; remote calls must use RemoteExecutionService."""
    if bridge is not None or ctx is not None:
        raise UnsupportedToolError(
            "Remote execution through resolve_provider is disabled; use RemoteExecutionService"
        )
    return LocalExecutionProvider(executor)