"""ExecutionProvider 单元测试。

覆盖：
- 核心模型验证（ExecutionRequest, ExecutionHandle, ExecutionStatus, ExecutionOutputs）
- ToolProbeResult 模型
- LocalExecutionProvider：probe / submit / query / collect
- RemoteExecutionProvider：基本结构验证
- resolve_provider 选择逻辑
- Protocol runtime_checkable 验证
"""
from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.tools.eda.execution_provider import (
    ExecutionHandle,
    ExecutionOutputs,
    ExecutionProvider,
    ExecutionRequest,
    ExecutionState,
    ExecutionStatus,
    LocalExecutionProvider,
    RemoteExecutionProvider,
    ToolProbeResult,
    resolve_provider,
)

# ---------------------------------------------------------------------------
# 核心模型
# ---------------------------------------------------------------------------


class TestToolProbeResult:
    def test_available(self) -> None:
        result = ToolProbeResult(tool_name="yosys", status="OK", version="0.9")
        assert result.is_available is True

    def test_not_available(self) -> None:
        result = ToolProbeResult(tool_name="yosys", status="NOT_INSTALLED")
        assert result.is_available is False

    def test_from_probe_item_ok(self) -> None:
        from app.models.execution import ExecutionResult
        from app.tools.eda.probe import ProbeItem

        exec_result = ExecutionResult(
            command_key="yosys.version", argv=("yosys", "-version"),
            exit_code=0, stdout="Yosys 0.9+2356", duration_s=0.1,
        )
        item = ProbeItem(status="OK", raw_output="Yosys 0.9+2356", execution=exec_result)
        result = ToolProbeResult.from_probe_item("yosys", item)
        assert result.is_available is True
        assert result.version == "0.9"

    def test_from_probe_item_not_installed(self) -> None:
        from app.tools.eda.probe import ProbeItem

        item = ProbeItem(status="NOT_INSTALLED", reason="not in PATH")
        result = ToolProbeResult.from_probe_item("yosys", item)
        assert result.is_available is False
        assert result.reason == "not in PATH"


class TestExecutionRequest:
    def test_minimal_request(self) -> None:
        req = ExecutionRequest(
            run_id="r1", tool_name="yosys", command_key="yosys.synth",
        )
        assert req.tool_name == "yosys"
        assert req.timeout_s == 600.0
        assert req.input_files == {}

    def test_full_request(self) -> None:
        req = ExecutionRequest(
            run_id="r1", tool_name="vivado", command_key="vivado.synth",
            input_files={"script.tcl": b"synth_design -top fifo"},
            argv_positionals=("script.tcl",),
            timeout_s=1200.0,
            design_id="d1", top_module="fifo",
        )
        assert len(req.input_files) == 1
        assert req.timeout_s == 1200.0

    def test_frozen(self) -> None:
        req = ExecutionRequest(run_id="r1", tool_name="yosys", command_key="yosys.synth")
        with pytest.raises(ValidationError):
            req.tool_name = "changed"  # type: ignore[misc]


class TestExecutionHandle:
    def test_handle_creation(self) -> None:
        handle = ExecutionHandle(
            provider_kind="local", job_id="local-r1-yosys", tool_name="yosys",
        )
        assert handle.provider_kind == "local"
        assert isinstance(handle.submitted_at, datetime)


class TestExecutionStatus:
    def test_completed_status(self) -> None:
        handle = ExecutionHandle(
            provider_kind="local", job_id="j1", tool_name="yosys",
        )
        status = ExecutionStatus(
            handle=handle, state=ExecutionState.COMPLETED, exit_code=0,
        )
        assert status.state == ExecutionState.COMPLETED
        assert status.exit_code == 0


class TestExecutionOutputs:
    def test_outputs_with_files(self) -> None:
        handle = ExecutionHandle(
            provider_kind="local", job_id="j1", tool_name="yosys",
        )
        outputs = ExecutionOutputs(
            handle=handle,
            state=ExecutionState.COMPLETED,
            files={"netlist.v": b"module fifo; endmodule"},
            exit_code=0,
            combined_output="Synthesis complete",
        )
        assert "netlist.v" in outputs.files
        assert outputs.exit_code == 0


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------


class TestExecutionProviderProtocol:
    def test_local_is_provider(self) -> None:
        from app.runtime.process import ProcessExecutor
        executor = ProcessExecutor()
        provider = LocalExecutionProvider(executor)
        assert isinstance(provider, ExecutionProvider)

    def test_remote_is_provider(self) -> None:
        provider = RemoteExecutionProvider(bridge=MagicMock(), ctx=MagicMock())
        assert isinstance(provider, ExecutionProvider)


# ---------------------------------------------------------------------------
# LocalExecutionProvider
# ---------------------------------------------------------------------------


class TestLocalExecutionProvider:
    def test_probe_tool_not_installed(self) -> None:
        from app.runtime.process import ProcessExecutor
        executor = ProcessExecutor()
        provider = LocalExecutionProvider(executor)
        # yosys 大概率不在测试环境 PATH 上
        result = provider.probe_tool("yosys")
        # 不管结果如何，必须是合法的 ToolProbeResult
        assert result.tool_name == "yosys"
        assert result.status in ("OK", "NOT_INSTALLED", "UNSUPPORTED")

    def test_submit_and_query(self) -> None:
        from app.runtime.process import ProcessExecutor
        executor = ProcessExecutor()
        provider = LocalExecutionProvider(executor)

        # 使用一个必定失败的命令（工具不存在）
        request = ExecutionRequest(
            run_id="test-run",
            tool_name="nonexistent_tool",
            command_key="yosys.synth",
            workspace_path=str(executor.cwd),
        )
        handle = provider.submit(request)
        assert handle.provider_kind == "local"
        assert handle.tool_name == "nonexistent_tool"

        status = provider.query(handle)
        # 工具不存在 → 应该是 FAILED 或 NOT_INSTALLED
        assert status.state in (
            ExecutionState.FAILED,
            ExecutionState.NOT_INSTALLED,
        )

    def test_collect_returns_files(self) -> None:
        from app.runtime.process import ProcessExecutor
        executor = ProcessExecutor()
        provider = LocalExecutionProvider(executor)

        request = ExecutionRequest(
            run_id="test-run",
            tool_name="nonexistent_tool",
            command_key="yosys.synth",
            workspace_path=str(executor.cwd),
        )
        handle = provider.submit(request)
        outputs = provider.collect(handle)
        # 至少能返回 ExecutionOutputs
        assert isinstance(outputs, ExecutionOutputs)
        assert outputs.handle is handle

    def test_cancel_returns_false(self) -> None:
        from app.runtime.process import ProcessExecutor
        executor = ProcessExecutor()
        provider = LocalExecutionProvider(executor)

        handle = ExecutionHandle(
            provider_kind="local", job_id="j1", tool_name="yosys",
        )
        assert provider.cancel(handle) is False


# ---------------------------------------------------------------------------
# RemoteExecutionProvider
# ---------------------------------------------------------------------------


class TestRemoteExecutionProvider:
    def test_probe_returns_unsupported(self) -> None:
        provider = RemoteExecutionProvider(bridge=MagicMock(), ctx=MagicMock())
        result = provider.probe_tool("yosys")
        assert result.tool_name == "yosys"
        assert result.status == "UNSUPPORTED"

    def test_cancel_returns_false_on_error(self) -> None:
        bridge = MagicMock()
        bridge.cancel.side_effect = Exception("connection lost")
        provider = RemoteExecutionProvider(bridge=bridge, ctx=MagicMock())

        handle = ExecutionHandle(
            provider_kind="remote", job_id="remote-123", tool_name="vivado",
        )
        assert provider.cancel(handle) is False


# ---------------------------------------------------------------------------
# resolve_provider
# ---------------------------------------------------------------------------


class TestResolveProvider:
    def test_local_when_no_bridge(self) -> None:
        from app.runtime.process import ProcessExecutor
        executor = ProcessExecutor()
        provider = resolve_provider(executor)
        assert isinstance(provider, LocalExecutionProvider)

    def test_remote_when_bridge_provided(self) -> None:
        from app.runtime.process import ProcessExecutor
        executor = ProcessExecutor()
        bridge = MagicMock()
        ctx = MagicMock()
        provider = resolve_provider(executor, bridge=bridge, ctx=ctx)
        assert isinstance(provider, RemoteExecutionProvider)


# ---------------------------------------------------------------------------
# ExecutionState
# ---------------------------------------------------------------------------


class TestExecutionState:
    def test_all_states_exist(self) -> None:
        assert ExecutionState.PENDING == "pending"
        assert ExecutionState.RUNNING == "running"
        assert ExecutionState.COMPLETED == "completed"
        assert ExecutionState.FAILED == "failed"
        assert ExecutionState.CANCELLED == "cancelled"
        assert ExecutionState.NOT_INSTALLED == "not_installed"
        assert ExecutionState.LICENSE_UNAVAILABLE == "license_unavailable"
        assert ExecutionState.UNSUPPORTED == "unsupported"
        assert ExecutionState.TIMEOUT == "timeout"
