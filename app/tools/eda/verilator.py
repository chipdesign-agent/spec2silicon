"""Verilator 适配器。

版本门禁依据 ``COMPAT.md`` §2：cocotb 2.x 要求 Verilator ≥ 5.036。
职责：版本探测 + 门禁（Phase 1）、静态检查 lint（Phase 3）。**不产生仿真结论**。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.results import LintSummary, VersionParts
from app.observability.logging import get_logger
from app.runtime.process import ProcessExecutor
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.base import EDAAdapter

logger = get_logger("tools.eda.verilator")

#: cocotb 2.x 的最低 Verilator 版本（COMPAT.md §2）
COCOTB_MIN_VERILATOR = VersionParts(major=5, minor=36, patch=0)

_VERSION_TOKEN_RE = re.compile(r"Verilator\s+(\d+\.\d+(?:\.\d+)?)", re.IGNORECASE)

#: lint 输出里的诊断行（Verilator 用 ``%Error`` / ``%Warning`` 前缀）
_ERROR_LINE_RE = re.compile(r"^%Error", re.MULTILINE)
_WARNING_LINE_RE = re.compile(r"^%Warning", re.MULTILINE)

#: ``verilator.lint`` 白名单命令使用的固定 flags（与 whitelist 登记保持一致）
LINT_FLAGS: tuple[str, ...] = ("--lint-only", "-Wall", "-Wno-fatal", "-sv", "--timing")


class Linter(Protocol):
    """静态检查入口的结构化契约（图节点只依赖它）。"""

    def lint(
        self,
        *,
        run_id: str,
        store: ArtifactStore,
        design: str,
        rtl: Path | str,
        timeout_s: float | None = None,
    ) -> LintSummary: ...


class VerilatorAdapter(EDAAdapter):
    tool = "verilator"
    version_command = "verilator.version"
    lint_command = "verilator.lint"

    def __init__(
        self,
        executor: ProcessExecutor,
        *,
        minimum_version: VersionParts | None = None,
    ) -> None:
        super().__init__(
            executor, minimum_version=minimum_version or COCOTB_MIN_VERILATOR
        )

    def parse_version(self, output: str) -> str | None:
        """取 ``Verilator <版本>`` 的原文（例如工具自己报的 ``5.050``）。

        不归一化成 ``5.50.0``：写出环境报告 / COMPAT 时必须与 ``verilator --version``
        逐字一致，比较交给 :class:`VersionParts`。
        """
        match = _VERSION_TOKEN_RE.search(output or "")
        if not match:
            return super().parse_version(output)
        return match.group(1)

    def describe(self) -> str:
        return (
            "Verilator 仿真器：探测版本并校验 ≥ "
            f"{self._minimum_version}（cocotb 2.x 要求）"
        )

    # ------------------------------------------------------------------ lint

    def lint(
        self,
        *,
        run_id: str,
        store: ArtifactStore,
        design: str,
        rtl: Path | str,
        timeout_s: float | None = None,
    ) -> LintSummary:
        """对单个 RTL 文件做静态检查（``--lint-only``）。

        红线 1：返回的 ``LintSummary.clean`` **不能**当作仿真 PASS；
        只有 ``results.xml`` 的计数才能判定通过。
        """
        rtl_path = Path(rtl)
        execution = self._executor.run(
            self.lint_command,
            flags=LINT_FLAGS,
            positionals=(str(rtl_path),),
            timeout_s=timeout_s,
        )
        output = execution.combined_output
        summary = LintSummary(
            run_id=run_id,
            design=design,
            rtl=rtl_path.name,
            exit_code=execution.exit_code,
            timed_out=execution.timed_out,
            error_count=len(_ERROR_LINE_RE.findall(output)),
            warning_count=len(_WARNING_LINE_RE.findall(output)),
            log=self._store_log(store=store, run_id=run_id, execution=execution),
        )
        logger.info(
            "lint finished",
            extra={
                "design": design,
                "rtl": rtl_path.name,
                "exit_code": execution.exit_code,
                "errors": summary.error_count,
                "warnings": summary.warning_count,
            },
        )
        return summary

    @staticmethod
    def _store_log(
        *, store: ArtifactStore, run_id: str, execution: ExecutionResult
    ) -> ArtifactRef:
        return store.put_text(
            run_id=run_id,
            name="verilator_lint",
            text=(
                f"# command: {' '.join(execution.argv)}\n"
                f"# cwd: {execution.cwd}\n"
                f"# exit_code: {execution.exit_code} timed_out: {execution.timed_out}\n"
                f"===== output =====\n{execution.combined_output}\n"
            ),
            kind=ArtifactKind.LOG,
            filename="verilator_lint.log",
        )
