"""Verilator 覆盖率：严格解析分类型 LCOV 与摘要，执行独立的真实覆盖率构建。

不解析 RTL 推算覆盖率；不把 toggle.info 的 DA 行数当翻转点数。
仅支持 --annotate-min 1 导出的 LCOV，BRH 与 BRDA 不一致时拒收。
"""

from __future__ import annotations

import json
import math
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.errors import (
    ConfigurationError,
    CoverageExecutionError,
    CoverageReportEmptyError,
    CoverageReportFormatError,
    CoverageReportMismatchError,
    CoverageReportMissingError,
    CoverageTimeoutError,
    ToolNotInstalledError,
)
from app.models.artifacts import ArtifactRef
from app.models.coverage import (
    CoverageAssessment,
    CoverageFile,
    CoverageMetric,
    CoveragePolicy,
    CoverageQuality,
    CoverageReport,
    CoverageRun,
    CoverageThresholds,
)
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.results import derive_simulation_verdict
from app.runtime.isolation import (
    SandboxPlan,
    install_sandbox,
    sandbox_mount_plan,
)
from app.runtime.process import ProcessExecutor
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.results_xml import parse_results_xml


def _read(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise CoverageReportMissingError("覆盖率报告不存在", path=str(path)) from exc
    except (OSError, UnicodeError) as exc:
        raise CoverageReportFormatError("无法读取 UTF-8 报告", path=str(path)) from exc
    if not text.strip():
        raise CoverageReportEmptyError("覆盖率报告为空", path=str(path))
    return text


def _uint(text: str) -> int:
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError("应为非负整数")
    return int(text)


@dataclass
class _Record:
    lines: dict[int, int] = field(default_factory=dict)
    points: dict[str, int] = field(default_factory=dict)
    totals: dict[str, int] = field(default_factory=dict)


def _metric(counts: dict) -> CoverageMetric:
    return CoverageMetric(total=len(counts), hit=sum(value > 0 for value in counts.values()))


def _lcov(path: Path, *, toggle: bool) -> dict[str, _Record]:
    records: dict[str, _Record] = {}
    current: _Record | None = None
    try:
        for _number, raw in enumerate(_read(path).splitlines(), 1):
            if raw == "TN:verilator_coverage" and current is None:
                continue
            if raw.startswith("SF:"):
                source = raw[3:]
                if current is not None or not source or source in records:
                    raise ValueError("嵌套、空或重复 SF")
                current = records[source] = _Record()
                continue
            if current is None:
                raise ValueError("记录必须从 SF 开始")
            if raw == "end_of_record":
                if not current.lines:
                    raise ValueError("SF 没有 DA 数据")
                line, point = _metric(current.lines), _metric(current.points)
                expected = {"LF": line.total, "LH": line.hit, "BRF": point.total, "BRH": point.hit}
                if not {"BRF", "BRH"}.issubset(current.totals):
                    raise ValueError("缺少 BRF/BRH 汇总")
                for key, value in current.totals.items():
                    if value != expected[key]:
                        raise CoverageReportMismatchError(
                            "LCOV 汇总与明细不一致；要求 --annotate-min 1",
                            path=str(path),
                            field=key,
                            reported=value,
                            parsed=expected[key],
                        )
                if toggle and not current.points:
                    raise ValueError("toggle 报告缺少 BRDA 点")
                if not toggle and current.points:
                    raise ValueError("行报告混入其他类型；必须 --filter-type line")
                if any(int(key.split(":")[0]) not in current.lines for key in current.points):
                    raise ValueError("BRDA 行号没有对应 DA")
                current = None
                continue
            tag, sep, value = raw.partition(":")
            if not sep:
                raise ValueError("无效 LCOV 记录")
            if tag == "DA":
                parts = value.split(",")
                if len(parts) != 2:
                    raise ValueError("DA 必须有行号和次数")
                line, count = map(_uint, parts)
                if line == 0 or line in current.lines:
                    raise ValueError("零行号或重复 DA")
                current.lines[line] = count
            elif tag == "BRDA":
                parts = value.split(",")
                if len(parts) != 4:
                    raise ValueError("BRDA 必须有四项")
                line, block, branch = map(_uint, parts[:3])
                count = 0 if parts[3] == "-" else _uint(parts[3])
                key = f"{line}:{block}:{branch}"
                if not line or key in current.points:
                    raise ValueError("零行号或重复 BRDA")
                current.points[key] = count
            elif tag in {"LF", "LH", "BRF", "BRH"}:
                if tag in current.totals:
                    raise ValueError("重复汇总字段")
                current.totals[tag] = _uint(value)
            else:
                raise ValueError(f"不支持的 LCOV 标签：{tag}")
        if current is not None or not records:
            raise ValueError("记录未结束或无 SF")
    except ValueError as exc:
        raise CoverageReportFormatError(
            "LCOV 格式错误",
            path=str(path),
            line=_number,
            detail=str(exc),
        ) from exc
    return records


_SUMMARY = re.compile(r"\s*(\w+)\s*:\s*(\d+\.\d+)%\s*\(\s*(\d+)/\s*(\d+)\)")


def _summary(path: Path) -> dict[str, CoverageMetric]:
    rows = _read(path).splitlines()
    if rows[0] != "Coverage Summary:":
        raise CoverageReportFormatError("不是 Verilator Coverage Summary", path=str(path))
    result: dict[str, CoverageMetric] = {}
    for row in rows[1:]:
        match = _SUMMARY.fullmatch(row)
        if not match or match[1] in result:
            raise CoverageReportFormatError("摘要格式错误或重复类型", path=str(path))
        kind, percent, hit, total = match.groups()
        if int(hit) > int(total):
            raise CoverageReportMismatchError("摘要命中数超过总数", path=str(path))
        metric = CoverageMetric(hit=int(hit), total=int(total))
        if abs(float(percent) - (metric.percent or 0)) > 0.051:
            raise CoverageReportMismatchError("摘要百分比与计数不一致", path=str(path))
        result[kind] = metric
    if not {"line", "toggle"}.issubset(result):
        raise CoverageReportFormatError("摘要缺少 line/toggle", path=str(path))
    return result


def parse_coverage(
    line_info: Path | str, toggle_info: Path | str, summary: Path | str
) -> CoverageReport:
    """行数来自 line LCOV DA；翻转点来自 toggle LCOV BRDA（line:block:branch）。"""
    lines = _lcov(Path(line_info), toggle=False)
    toggles = _lcov(Path(toggle_info), toggle=True)
    tool = _summary(Path(summary))
    files = []
    for source in sorted(lines.keys() | toggles.keys()):
        line_counts = lines.get(source, _Record()).lines
        toggle_counts = toggles.get(source, _Record()).points
        files.append(
            CoverageFile(
                source=source,
                line=_metric(line_counts),
                toggle=_metric(toggle_counts),
                line_counts=line_counts,
                toggle_counts=toggle_counts,
            )
        )
    line = CoverageMetric(
        total=sum(f.line.total for f in files), hit=sum(f.line.hit for f in files)
    )
    toggle = CoverageMetric(
        total=sum(f.toggle.total for f in files), hit=sum(f.toggle.hit for f in files)
    )
    if not line.total or not toggle.total:
        raise CoverageReportEmptyError("报告没有可统计的行/翻转点")
    if toggle != tool["toggle"]:
        raise CoverageReportMismatchError("toggle BRDA 与工具摘要不一致")
    # 工具摘要统计 line 点，LCOV 按源代码行折叠，两者保留各自口径。
    return CoverageReport(line=line, toggle=toggle, per_file=files, tool_summary=tool)


def check_quality(report: CoverageReport, thresholds: CoverageThresholds) -> CoverageQuality:
    """纯质量检查，不读取或修改仿真判据。"""

    def meets(metric: CoverageMetric, minimum: float | None) -> bool | None:
        if minimum is None:
            return None
        return metric.percent is not None and metric.percent >= minimum

    line = meets(report.line, thresholds.line_min)
    toggle = meets(report.toggle, thresholds.toggle_min)
    return CoverageQuality(
        thresholds=thresholds,
        line_pass=line,
        toggle_pass=toggle,
        passed=all(item is not False for item in (line, toggle)),
    )


def assess_coverage(reports: tuple[CoverageReport | None, ...], policy: CoveragePolicy, *,
                    functional_complete: bool = False, functional_total: int = 0,
                    functional_hit: int | None = None) -> CoverageAssessment:
    """只消费真实报告解析结果；不把 XML PASS 转成覆盖命中。"""
    if not reports or any(report is None for report in reports):
        return CoverageAssessment(status="unknown", policy=policy, reason_code="COVERAGE_REPORT_INCOMPLETE")
    if any(not report.line.total or not report.toggle.total for report in reports if report is not None):
        return CoverageAssessment(status="unknown", policy=policy, reason_code="COVERAGE_ZERO_DENOMINATOR")
    if policy.thresholds is None and not policy.functional_required:
        return CoverageAssessment(status="not_run", policy=policy, reason_code="NO_QUALITY_REQUIREMENT")
    if policy.functional_required and (
        not functional_complete or functional_total <= 0 or functional_hit is None
        or not 0 <= functional_hit <= functional_total
    ):
        return CoverageAssessment(status="unknown", policy=policy, reason_code="FUNCTIONAL_REPORT_INCOMPLETE")
    checks = (() if policy.thresholds is None else tuple(
        check_quality(report, policy.thresholds) for report in reports if report is not None
    ))
    functional_pass = functional_hit == functional_total if policy.functional_required else None
    return CoverageAssessment(status="evaluated", policy=policy, metric_checks=checks,
                              functional_pass=functional_pass,
                              passed=all(item.passed for item in checks) and functional_pass is not False)


def archive_coverage(store: ArtifactStore, *, run_id: str, directory: Path,
                     name_prefix: str) -> tuple[ArtifactRef, ...]:
    """解析之前保留实际产物，转换失败也保留原始 dat 与逐命令日志。"""
    from app.tools.eda.cocotb_runner import artifact_name

    refs: list[ArtifactRef] = []
    for filename, kind in (
        ("coverage.dat", ArtifactKind.COVERAGE), ("coverage.info", ArtifactKind.COVERAGE),
        ("toggle.info", ArtifactKind.COVERAGE), ("summary.txt", ArtifactKind.REPORT),
        ("tool-version.txt", ArtifactKind.REPORT), ("results.xml", ArtifactKind.RESULTS_XML),
        ("execution.json", ArtifactKind.REPORT), ("simulation.exit", ArtifactKind.REPORT),
        ("simulation.log", ArtifactKind.LOG), ("export-line.json", ArtifactKind.REPORT),
        ("export-toggle.json", ArtifactKind.REPORT), ("export-summary.json", ArtifactKind.REPORT),
        ("coverage-conversion-error.json", ArtifactKind.REPORT),
    ):
        path = directory / filename
        if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= 16 * 1024**2:
            continue
        refs.append(store.put_file(run_id=run_id, name=artifact_name(name_prefix, filename.replace(".", "_")),
                                   source=path, kind=kind, filename=filename))
    return tuple(refs)


def export_coverage(executor: ProcessExecutor, directory: Path,
                    simulation: ExecutionResult, build: Path) -> None:
    """同一工作区内导出真实 dat，命令固定；不从 RTL 推导指标。"""
    dat = directory / "coverage.dat"
    if not dat.is_file():
        raise CoverageReportMissingError("未生成 coverage.dat")
    (directory / "simulation.exit").write_text(str(simulation.exit_code), encoding="utf-8")
    (directory / "simulation.log").write_text(simulation.combined_output, encoding="utf-8")
    metadata = json.loads((build / "build-key.json").read_text(encoding="utf-8"))
    versions = dict(metadata["tool_versions"])
    (directory / "tool-version.txt").write_text(versions["verilator"], encoding="utf-8")
    for name in ("line", "toggle", "summary"):
        output = directory / ("coverage.info" if name == "line" else f"{name}.info")
        args = (str(dat),) if name == "summary" else (str(output), str(dat))
        result = executor.run(f"coverage.{name}", positionals=args)
        text = result.model_dump_json(indent=2)
        (directory / f"export-{name}.json").write_text(text, encoding="utf-8")
        if result.exit_code != 0 or result.timed_out or result.stdout_truncated:
            raise CoverageExecutionError("覆盖率导出失败或输出不完整", report=name)
        if name == "summary":
            (directory / "summary.txt").write_text(result.stdout, encoding="utf-8")


class CoverageRunner:
    """调用固定 make coverage 目标；新目录、共享挂载计划、真实 XML、版本化归档。"""

    def __init__(
        self,
        executor: ProcessExecutor,
        store: ArtifactStore,
        *,
        repo_root: Path,
        example_dir: Path,
        sandbox: SandboxPlan,
        eda_env: str | None = None,
    ) -> None:
        self.example_dir = example_dir.resolve()
        self.repo_root = repo_root.resolve()
        if not self.example_dir.is_relative_to(self.repo_root):
            raise ConfigurationError("示例目录不在仓库内")
        if executor.sandboxed:
            raise ConfigurationError("CoverageRunner 接受未包装的执行器与显式 sandbox plan")
        self.plan = sandbox_mount_plan(
            sandbox, repo_root=self.repo_root, example_dir=self.example_dir
        )
        self.executor = install_sandbox(executor, self.plan)
        self.store = store
        self.eda_env = eda_env

    def run(
        self,
        *,
        rtl: Path | str = "rtl/fifo.sv",
        testbench: Path | str = "verification/fifo_test.py",
        seed: int = 20261112,
        expected_tests: int,
        timeout_s: float = 1800,
    ) -> CoverageRun:
        if expected_tests < 1 or not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ConfigurationError("expected_tests 与 timeout_s 必须为正数")
        paths = []
        for value in (rtl, testbench):
            path = Path(value)
            path = (
                (self.example_dir / path).resolve() if not path.is_absolute() else path.resolve()
            )
            if not path.is_relative_to(self.example_dir) or not path.is_file():
                raise ConfigurationError("输入必须是示例目录内的真实文件", path=str(path))
            paths.append(path)
        rtl_path, test_path = paths
        run_id = f"coverage-{uuid.uuid4().hex}"
        runner = CocotbRunner(self.executor, self.store, example_dir=self.example_dir,
                             design=self.example_dir.name)
        simulation = runner.run(run_id=run_id, rtl=str(rtl_path), testbench=str(test_path),
                                seed=seed, expected_tests=expected_tests, timeout_s=timeout_s,
                                coverage=True)
        run_dir = simulation.results_path.parent
        retained = archive_coverage(self.store, run_id=run_id, directory=run_dir, name_prefix="coverage")
        if simulation.coverage_error is not None:
            raise CoverageExecutionError("覆盖率转换未完成，原始产物已保留", run_dir=str(run_dir),
                                         artifacts=[ref.model_dump(mode="json") for ref in retained],
                                         conversion_error=simulation.coverage_error)
        result = simulation.execution
        log = self.store.put_text(
            run_id=run_id,
            name="coverage_execution",
            text=result.model_dump_json(indent=2),
            kind=ArtifactKind.LOG,
        )
        if result.timed_out:
            raise CoverageTimeoutError("覆盖率执行超时", run_dir=str(run_dir), log=log.uri)
        text = result.combined_output
        if not (run_dir / "coverage.dat").is_file():
            if "not found" in text.lower() or "command not found" in text.lower():
                raise ToolNotInstalledError("覆盖率工具链缺失", log=log.uri)
            raise CoverageExecutionError(
                "未产生 coverage.dat", exit_code=result.exit_code, run_dir=str(run_dir), log=log.uri
            )
        report = parse_coverage(
            run_dir / "coverage.info", run_dir / "toggle.info", run_dir / "summary.txt"
        )
        counts = parse_results_xml(run_dir / "results.xml")
        try:
            sim_exit = int(_read(run_dir / "simulation.exit").strip())
        except ValueError as exc:
            raise CoverageReportFormatError("simulation.exit 不是整数") from exc
        # 测试失败仍允许返回真实覆盖率；导出失败不允许伪装为测试失败。
        if result.exit_code != 0 and sim_exit == 0:
            raise CoverageExecutionError("覆盖率导出失败", exit_code=result.exit_code, log=log.uri)
        refs = [log]
        for name in (
            "coverage.dat",
            "coverage.info",
            "toggle.info",
            "summary.txt",
            "tool-version.txt",
            "results.xml",
            "simulation.exit",
            "simulation.log",
        ):
            kind = ArtifactKind.RESULTS_XML if name == "results.xml" else ArtifactKind.COVERAGE
            refs.append(
                self.store.put_file(
                    run_id=run_id, name=name.replace(".", "_"), source=run_dir / name, kind=kind
                )
            )
        for group in ("annotated-line", "annotated-toggle"):
            for index, path in enumerate(sorted((run_dir / group).rglob("*"))):
                if path.is_file():
                    refs.append(
                        self.store.put_file(
                            run_id=run_id,
                            name=f"{group}-{index}",
                            source=path,
                            kind=ArtifactKind.COVERAGE,
                        )
                    )
        isolation = self.plan.with_mounts(
            root=self.repo_root, read_only=True, writable=(run_dir,)
        ).describe()
        return CoverageRun(
            run_id=run_id,
            run_dir=str(run_dir),
            isolation=isolation,
            execution=result,
            counts=counts,
            simulation_verdict=derive_simulation_verdict(counts, expected_tests),
            report=report,
            artifacts=refs,
            coverage_dat_bytes=(run_dir / "coverage.dat").stat().st_size,
        )

    def assess(
        self,
        *,
        thresholds: CoverageThresholds,
        expected_tests: int,
        rtl: Path | str = "rtl/fifo.sv",
        testbench: Path | str = "verification/fifo_test.py",
        seed: int = 20261112,
        timeout_s: float = 1800,
    ) -> tuple[CoverageRun, CoverageQuality]:
        """给定设计与测试真实运行，并只对质量指标应用显式下限。"""
        run = self.run(
            rtl=rtl,
            testbench=testbench,
            expected_tests=expected_tests,
            seed=seed,
            timeout_s=timeout_s,
        )
        return run, check_quality(run.report, thresholds)
