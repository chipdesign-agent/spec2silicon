"""Verilator 适配器。

版本门禁依据 ``COMPAT.md`` §2：cocotb 2.x 要求 Verilator ≥ 5.036。
职责：版本探测 + 门禁（Phase 1）、静态检查 lint（Phase 3）。**不产生仿真结论**。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

from app.errors import ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.results import LintSummary, SourceLocation, VersionParts
from app.models.rtl_bundle import RTLBundle
from app.observability.logging import get_logger
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.base import EDAAdapter
from app.tools.eda.rtl_bundle import compile_arguments, materialize_bundle, read_bundle
from app.verification.packages.catalog import select_parameters

logger = get_logger("tools.eda.verilator")

#: cocotb 2.x 的最低 Verilator 版本（COMPAT.md §2）
COCOTB_MIN_VERILATOR = VersionParts(major=5, minor=36, patch=0)

_VERSION_TOKEN_RE = re.compile(r"Verilator\s+(\d+\.\d+(?:\.\d+)?)", re.IGNORECASE)

#: lint 输出里的诊断行（Verilator 用 ``%Error`` / ``%Warning`` 前缀）
_ERROR_LINE_RE = re.compile(r"^%Error", re.MULTILINE)
_WARNING_LINE_RE = re.compile(r"^%Warning", re.MULTILINE)

LINT_NATIVE_FILENAME = "verilator_lint.log"


def lint_diagnostic_counts(output: str) -> tuple[int, int]:
    return len(_ERROR_LINE_RE.findall(output)), len(_WARNING_LINE_RE.findall(output))


def lint_report(execution: ExecutionResult) -> bytes:
    """以原生诊断为正文，保留退出码；同一脱敏回执的报告字节可重验。"""
    return f"exit_code={execution.exit_code}\n{execution.combined_output}\n".encode()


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

    def lint_bundle(
        self, *, run_id: str, store: ArtifactStore, design: str,
        bundle: RTLBundle, verification_package: str = "legacy",
        timeout_s: float | None = None,
    ) -> LintSummary:
        if bundle.top != design:
            raise ConfigurationError("工程top与design不一致")
        select_parameters(design, verification_package, bundle.parameters)
        workspace = RunWorkspace.create("lint", parent_run_id=run_id)
        with workspace.active():
            execution = self.execute_bundle_lint(store=store, bundle=bundle, workspace=workspace.path,
                                                 timeout_s=timeout_s)
            output = execution.combined_output
            log = self._store_log(store=store, run_id=run_id, execution=execution)
            locations = self.bundle_locations(output=output, root=workspace.path / "rtl",
                bundle=bundle, texts=read_bundle(store, bundle), evidence=log)
            return LintSummary(
                run_id=run_id, design=design, rtl=bundle.entry_file,
                exit_code=execution.exit_code, timed_out=execution.timed_out,
                error_count=len(_ERROR_LINE_RE.findall(output)),
                warning_count=len(_WARNING_LINE_RE.findall(output)),
                log=log, source_locations=locations,
            )

    def execute_bundle_lint(
        self, *, store: ArtifactStore, bundle: RTLBundle, workspace: Path, timeout_s: float | None = None,
    ) -> ExecutionResult:
        materialized = materialize_bundle(store, workspace / "rtl", bundle)
        response = workspace / "sources.f"
        with response.open("x", encoding="utf-8") as handle:
            handle.write("\n".join(compile_arguments(materialized)) + "\n")
        return self._executor.for_workspace(workspace).run(
            "verilator.bundle_lint", positionals=(str(response),), timeout_s=timeout_s,
        )

    @staticmethod
    def bundle_locations(*, output: str, root: Path, bundle: RTLBundle,
                         texts: dict[str, str], evidence: ArtifactRef) -> tuple[SourceLocation, ...]:
        """只接受确定暂存路径与真实行范围；不按basename或信号猜测，未知映射留空。"""
        if any("`line" in text for text in texts.values()):
            return ()
        paths = {(root / item.path).resolve().as_posix(): item for item in bundle.files}
        pattern = re.compile(r"^%(Error|Warning)(?:-[A-Za-z0-9_]+)?: (.+?):([0-9]+)(?::([0-9]+))?:", re.MULTILINE)
        locations: list[SourceLocation] = []
        seen: set[tuple[str, int, int | None, str]] = set()
        for match in pattern.finditer(output):
            item = paths.get(match[2].replace("\\", "/"))
            if item is None:
                continue
            line = int(match[3])
            column = int(match[4]) if match[4] else None
            lines = texts[item.path].splitlines()
            if (
                line < 1
                or line > len(lines)
                or (column is not None and (column < 1 or column > len(lines[line - 1]) + 1))
            ):
                continue
            key = (item.path, line, column, match[1])
            if key in seen:
                continue
            seen.add(key)
            locations.append(SourceLocation(path=item.path, line=line, column=column,
                severity="error" if match[1] == "Error" else "warning", bundle_digest=bundle.digest,
                artifact=item.artifact, evidence=evidence))
            if len(locations) == 64:
                break
        return tuple(locations)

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
