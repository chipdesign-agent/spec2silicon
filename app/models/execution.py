"""子进程执行结果模型。

红线 1 的机械保障：``ExecutionResult.ok`` 只表示"进程正常结束且退出码为 0"，
**绝不**等价于仿真 PASS。仿真 PASS 必须由 :class:`SimulationSummary` 从 results.xml 计数得出。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ExecutionResult(BaseModel):
    """一次白名单命令的真实执行结果。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    command_key: str
    argv: tuple[str, ...]
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_s: float = Field(ge=0.0)
    timed_out: bool = False
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    truncated_bytes: int = Field(default=0, ge=0)
    cwd: str | None = None

    @property
    def ok(self) -> bool:
        """进程层面的成功。**不代表仿真通过**。"""
        return self.exit_code == 0 and not self.timed_out

    @property
    def combined_output(self) -> str:
        if not self.stderr:
            return self.stdout
        if not self.stdout:
            return self.stderr
        return f"{self.stdout}\n--- stderr ---\n{self.stderr}"

    def summary(self, max_chars: int = 2000) -> str:
        """给日志/LLM 用的短摘要，避免把整个日志塞进 State。"""
        body = self.combined_output.strip()
        if len(body) > max_chars:
            body = body[:max_chars] + f"\n... ({len(body) - max_chars} chars truncated)"
        return f"$ {' '.join(self.argv)}\nexit={self.exit_code} timed_out={self.timed_out}\n{body}"
