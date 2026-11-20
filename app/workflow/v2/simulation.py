"""v2 仿真适配：把 CocotbRunner 的真实证据翻译成 v2 阶段证据。

三条不加宽的原则：

* 结论只来自 ``results.xml`` 计数（``SimulationSummary.verdict``），不看退出码；
* 可见性**显式**校验：由注册表推出的测试台路径必须能推断出请求的可见性，
  否则直接报配置错误——不允许"路径碰巧像隐藏测试"就当成隐藏测试；
* ``trace_format=fst`` 不被静默降级成 vcd：当前 runner 只接 vcd，
  请求 FST 时由服务层抛 ``UnsupportedToolError``。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.agent.failure_classifier import ControlRun
from app.errors import ConfigurationError, SimulationResultError
from app.models.artifacts import ArtifactRef
from app.models.coverage import CoverageReport
from app.models.enums import ArtifactKind
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import SimulationRun, artifact_name
from app.tools.eda.coverage import parse_coverage
from app.workflow.v2.contracts import Visibility
from app.workflow.v2.registry import DesignProfile
from app.workflow.v2.schemas import (
    CoverageEvidenceV2,
    SimulationEvidenceV2,
    WorkflowOptionsV2,
)


class Runner(Protocol):
    """只声明本模块用到的执行入口；真实实现是 ``CocotbRunner``。"""

    def run(
        self,
        *,
        run_id: str,
        rtl: str,
        seed: int | None = None,
        expected_tests: int | None = None,
        timeout_s: float | None = None,
        waves: bool = False,
        testbench: str | None = None,
        coverage: bool = False,
        assertions: Path | None = None,
    ) -> SimulationRun: ...


@dataclass(frozen=True)
class SimulationOutcome:
    """一次阶段仿真的产物：证据 + 需要登记进 State 的 Artifact。"""

    visibility: Visibility
    evidence: SimulationEvidenceV2
    artifacts: tuple[ArtifactRef, ...]

    @property
    def passed(self) -> bool:
        return self.evidence.passed


@dataclass(frozen=True)
class SimulationTarget:
    """注册表推出来的测试台与预期计数（可见性已交叉校验）。"""

    visibility: Visibility
    testbench: str
    expected_tests: int


@dataclass(frozen=True)
class CoverageOutcome:
    """一次覆盖率构建的计数、工具报告与要登记的 Artifact。"""

    evidence: CoverageEvidenceV2
    report: CoverageReport
    artifacts: tuple[ArtifactRef, ...]

    @property
    def passed(self) -> bool:
        return self.evidence.passed


class CocotbSimulation:
    """面向 v2 阶段的仿真门面；不改变 runner 的任何判定口径。"""

    def __init__(
        self,
        runner: Runner,
        store: ArtifactStore,
        *,
        root: Path,
        example_dir: Path,
        profile: DesignProfile,
        options: WorkflowOptionsV2,
    ) -> None:
        self._runner = runner
        self._store = store
        self._root = root.resolve()
        self._example_dir = example_dir.resolve()
        self._profile = profile
        self._options = options
        self._example_rel = self._example_dir.relative_to(self._root)
        if not self._example_dir.is_relative_to(repository_root()):
            raise ConfigurationError("示例目录必须位于仓库内", example_dir=str(self._example_dir))
        self._waves = self._waves_requested(options)

    @staticmethod
    def _waves_requested(options: WorkflowOptionsV2) -> bool:
        if options.trace_format == "fst":
            from app.errors import UnsupportedToolError

            raise UnsupportedToolError(
                "v2 仿真暂未接通 FST 波形（runner 只支持 vcd/none），不做静默降级",
                trace_format=options.trace_format,
            )
        return options.trace_format == "vcd"

    # ------------------------------------------------------------------ 目标

    def target(self, visibility: Visibility) -> SimulationTarget:
        suite = self._profile.suite(visibility)
        relative = Path(suite.path)
        if relative.is_absolute():  # pragma: no cover - 注册表只放相对路径
            raise ConfigurationError("注册表测试路径必须是仓库相对路径", path=suite.path)
        bench = relative.relative_to(self._example_rel)
        inferred = "hidden" if "verification_hidden" in bench.parts else "visible"
        if inferred != visibility:
            raise ConfigurationError(
                "测试台路径与请求可见性不一致（拒绝靠路径推断可见性）",
                visibility=visibility,
                testbench=bench.as_posix(),
            )
        return SimulationTarget(
            visibility=visibility, testbench=bench.as_posix(), expected_tests=suite.expected_tests
        )

    def relative_rtl(self, path: Path) -> str:
        """把仓库内的候选文件表达成相对 ``example_dir`` 的路径（runner 会解析成绝对路径）。"""
        target = path.resolve()
        if not target.is_relative_to(repository_root()):
            raise ConfigurationError("候选 RTL 必须落在仓库内", path=str(target))
        repo_relative = target.relative_to(repository_root())
        return "/".join([".."] * len(self._example_rel.parts) + list(repo_relative.parts))

    def assertion_path(self) -> Path | None:
        if not self._options.assertions:
            return None
        return (self._root / self._profile.assertions).resolve()

    # ------------------------------------------------------------------ 执行

    def run(
        self,
        *,
        run_id: str,
        rtl_path: Path,
        visibility: Visibility,
        attempt: int,
    ) -> SimulationOutcome:
        target = self.target(visibility)
        run = self._runner.run(
            run_id=run_id,
            rtl=self.relative_rtl(rtl_path),
            seed=self._options.seed,
            expected_tests=target.expected_tests,
            timeout_s=self._options.timeout_s,
            waves=self._waves,
            testbench=target.testbench,
            coverage=False,
            assertions=self.assertion_path(),
        )
        evidence, artifacts = self._evidence(
            run_id, run, visibility=visibility, expected_tests=target.expected_tests
        )
        return SimulationOutcome(visibility=visibility, evidence=evidence, artifacts=artifacts)

    def coverage(self, *, run_id: str, rtl_path: Path) -> CoverageOutcome:
        """用同一公开测试台跑一遍覆盖率构建；只有仿真计数也全过才算通过。"""
        target = self.target("visible")
        run = self._runner.run(
            run_id=run_id,
            rtl=self.relative_rtl(rtl_path),
            seed=self._options.seed,
            expected_tests=target.expected_tests,
            timeout_s=self._options.timeout_s,
            waves=False,
            testbench=target.testbench,
            coverage=True,
            assertions=None,
        )
        directory = run.results_path.parent
        report = parse_coverage(
            directory / "coverage.info", directory / "toggle.info", directory / "summary.txt"
        )
        execution_path = directory / "execution.json"
        if not execution_path.is_file():
            raise SimulationResultError(
                "覆盖率执行报告缺失，不能证明本次工具调用", path=str(execution_path)
            )
        execution_ref = self._store.put_file(
            run_id=run_id,
            name=artifact_name(self._profile.design, "v2", "coverage", "execution"),
            source=execution_path,
            kind=ArtifactKind.REPORT,
            media_type="application/json",
            filename="execution.json",
        )
        artifacts: list[ArtifactRef] = [run.summary.results_xml, execution_ref]
        if run.summary.log is not None:
            artifacts.append(run.summary.log)
        # 覆盖率原始报告只归档工具真实产物；缺失即无证据，不由计数反推。
        for filename, kind, media_type in (
            ("coverage.info", ArtifactKind.COVERAGE, "text/plain; charset=utf-8"),
            ("toggle.info", ArtifactKind.COVERAGE, "text/plain; charset=utf-8"),
            ("summary.txt", ArtifactKind.REPORT, "text/plain; charset=utf-8"),
            ("tool-version.txt", ArtifactKind.REPORT, "text/plain; charset=utf-8"),
        ):
            path = directory / filename
            if not path.is_file() or not 0 < path.stat().st_size <= 16 * 1024**2:
                continue
            artifacts.append(
                self._store.put_file(
                    run_id=run_id,
                    name=artifact_name(
                        self._profile.design, "v2", "coverage", filename.replace(".", "_")
                    ),
                    source=path,
                    kind=kind,
                    media_type=media_type,
                    filename=filename,
                )
            )
        counts = run.summary.counts
        evidence = CoverageEvidenceV2(
            results_xml=run.summary.results_xml,
            execution=execution_ref,
            line=report.line,
            toggle=report.toggle,
            tests=counts.tests,
            failures=counts.failures,
            skipped=counts.skipped,
            expected_tests=target.expected_tests,
            exit_code=run.execution.exit_code,
            timed_out=run.execution.timed_out,
        )
        return CoverageOutcome(evidence=evidence, report=report, artifacts=tuple(artifacts))

    def control(self, *, run_id: str) -> ControlRun:
        """golden RTL + 同一可见测试台的对照运行（用于失败归因）。"""
        try:
            run = self._runner.run(
                run_id=run_id,
                rtl=Path(self._profile.golden_rtl).relative_to(self._example_rel).as_posix(),
                seed=self._options.seed,
                expected_tests=self._profile.visible.expected_tests,
                timeout_s=self._options.timeout_s,
                waves=False,
                testbench=self.target("visible").testbench,
                coverage=False,
                assertions=None,
            )
        except SimulationResultError as exc:
            return ControlRun(ran=False, passed=False, detail=exc.message)
        detail = (
            f"golden RTL：tests={run.summary.counts.tests} failures={run.summary.counts.failures}"
            f" verdict={run.summary.verdict.value}"
        )
        return ControlRun(ran=True, passed=run.summary.passed, detail=detail)

    # ------------------------------------------------------------------ 证据

    def _evidence(
        self,
        run_id: str,
        run: SimulationRun,
        *,
        visibility: Visibility,
        expected_tests: int,
    ) -> tuple[SimulationEvidenceV2, tuple[ArtifactRef, ...]]:
        execution_path = run.results_path.parent / "execution.json"
        if not execution_path.is_file():
            raise SimulationResultError(
                "仿真执行报告缺失，不能证明本次工具调用", path=str(execution_path)
            )
        execution_ref = self._store.put_file(
            run_id=run_id,
            name=artifact_name(self._profile.design, "v2", visibility, "execution"),
            source=execution_path,
            kind=ArtifactKind.REPORT,
            media_type="application/json",
            filename="execution.json",
        )
        counts = run.summary.counts
        evidence = SimulationEvidenceV2(
            results_xml=run.summary.results_xml,
            execution=execution_ref,
            tests=counts.tests,
            failures=counts.failures,
            skipped=counts.skipped,
            expected_tests=expected_tests,
            exit_code=run.execution.exit_code,
            timed_out=run.execution.timed_out,
            failure_window=run.failure_window,
            waveform=run.summary.waveform,
        )
        artifacts: list[ArtifactRef] = [evidence.results_xml, execution_ref]
        if run.summary.log is not None:
            artifacts.append(run.summary.log)
        if run.summary.waveform is not None:
            artifacts.append(run.summary.waveform)
        if run.failure_window is not None:
            artifacts.append(run.failure_window)
        return evidence, tuple(artifacts)
