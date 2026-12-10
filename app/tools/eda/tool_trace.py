"""受管入口观测的真实子进程回执，不以外层容器退出替代工具执行。"""

from __future__ import annotations

from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.models.execution import ExecutionResult
from app.security.redaction import redact_text
from app.tools.eda.build import CXX_PROBES

TOOL_TRACE_FILENAME = "tool_trace.json"
TOOL_TRACE_LIMIT = 2 * 1024 * 1024
_SIMULATION_PREFIX = ("verilator.version", "cocotb.version", "make.version")
_COMPILER_PROBE_SEQUENCES = frozenset({CXX_PROBES, *((key,) for key in CXX_PROBES)})
# 仅保留固定的容器内公开路径；宿主路径以及工作区参数仍走通用脱敏。
_SIMULATION_RECIPE_ARGS = frozenset({
    "/src/app/tools/eda/simulation.mk", "VERIF_DIR=/src/examples/fifo/verification", "REPO_ROOT=/src",
})


class ObservedToolCall(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    started_at: AwareDatetime
    finished_at: AwareDatetime
    execution: ExecutionResult

    @model_validator(mode="after")
    def check_clock(self) -> Self:
        if self.started_at > self.finished_at or not self.execution.argv:
            raise ValueError("工具回执的时间或命令为空或无效")
        return self


class ToolTrace(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    calls: tuple[ObservedToolCall, ...] = Field(min_length=1, max_length=32)

    def require_lint(self, main: ExecutionResult) -> None:
        keys = tuple(call.execution.command_key for call in self.calls)
        if keys != ("verilator.version", "verilator.bundle_lint") or self.calls[-1].execution != main:
            raise ValueError("静态检查工具轨迹缺少一致的 Verilator 回执")
        probe, lint = self.calls
        if (not probe.execution.ok or not probe.execution.combined_output.strip().startswith("Verilator ")
                or probe.finished_at > lint.started_at or main.timed_out
                or main.stdout_truncated or main.stderr_truncated):
            raise ValueError("Verilator 版本、时序或静态检查回执不完整")

    def require_simulation(self, main: ExecutionResult) -> None:
        """固定仿真配方至少有四组真实版本探测和一次 make 仿真入口。"""
        if self.calls[-1].execution != main or main.command_key != "make.bundle_sim":
            raise ValueError("仿真工具轨迹缺少一致的 make 回执")
        if any(a.finished_at > b.started_at for a, b in zip(self.calls[:-1], self.calls[1:], strict=True)):
            raise ValueError("工具轨迹顺序无效")
        probes = tuple(call.execution for call in self.calls[:-1])
        keys = tuple(probe.command_key for probe in probes)
        if keys[:3] != _SIMULATION_PREFIX or keys[3:] not in _COMPILER_PROBE_SEQUENCES:
            raise ValueError("工具轨迹出现未登记、缺失或重复的版本探测")
        for probe in (*probes[:3], probes[-1]):
            if not probe.ok or not probe.combined_output.strip():
                raise ValueError("工具轨迹缺少真实版本输出")


def redact_execution(result: ExecutionResult) -> ExecutionResult:
    recipe_args = _SIMULATION_RECIPE_ARGS if result.command_key == "make.bundle_sim" else frozenset()
    return result.model_copy(update={
        "argv": tuple(token if token in recipe_args else redact_text(token) for token in result.argv), "cwd": None,
        "stdout": redact_text(result.stdout), "stderr": redact_text(result.stderr),
    })


def read_tool_trace(raw: bytes) -> ToolTrace:
    if not 0 < len(raw) <= TOOL_TRACE_LIMIT:
        raise ValueError("工具轨迹体积超限")
    trace = ToolTrace.model_validate_json(raw)
    return ToolTrace(calls=tuple(call.model_copy(update={"execution": redact_execution(call.execution)})
                                 for call in trace.calls))
