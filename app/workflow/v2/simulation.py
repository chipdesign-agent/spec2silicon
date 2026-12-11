"""v2 仿真适配：把 CocotbRunner 的真实证据翻译成 v2 阶段证据。

三条不加宽的原则：

* 结论只来自 ``results.xml`` 计数（``SimulationSummary.verdict``），不看退出码；
* 可见性**显式**校验：由注册表推出的测试台路径必须能推断出请求的可见性，
  否则直接报配置错误——不允许"路径碰巧像隐藏测试"就当成隐藏测试；
* ``trace_format=fst`` 不被静默降级成 vcd：当前 runner 只接 vcd，
  请求 FST 时由服务层抛 ``UnsupportedToolError``。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.agent.failure_classifier import ControlRun
from app.errors import ChipDesignError, ConfigurationError, CoverageReportError, SimulationResultError
from app.models.artifacts import ArtifactRef
from app.models.coverage import CoverageReport
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import RTLBundle
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import SimulationRun, artifact_name, validate_archived_simulation
from app.tools.eda.coverage import archive_coverage, assess_coverage, parse_coverage
from app.tools.eda.functional_coverage import parse_functional_coverage
from app.tools.eda.results_xml import validate_test_inventory
from app.tools.eda.rtl_bundle import store_registered_bundle
from app.verification.mutation_v2.models import MutationEvidence, MutationPolicy
from app.verification.packages.scenes import load_scene_manifest
from app.workflow.v2.contracts import Visibility, content_digest
from app.workflow.v2.dependencies import DependencyManifest
from app.workflow.v2.registry import DesignProfile, TestSuite
from app.workflow.v2.schemas import (
    CoverageEvidenceV2,
    CoverageSuiteEvidence,
    SimulationEvidenceV2,
    StageResultV2,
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
        bundle: RTLBundle | None = None, verification_package: str = "legacy",
        verification_files: tuple[Path, ...] = (), verification_digest: str | None = None,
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
    report: CoverageReport | None
    artifacts: tuple[ArtifactRef, ...]

    @property
    def passed(self) -> bool:
        return self.evidence.gate_passed


def validate_simulation_stage(*, store: ArtifactStore, profile: DesignProfile,
                              manifest: DependencyManifest, result: StageResultV2,
                              visibility: Visibility, require_passed: bool = True,
                              reuse: bool = False) -> None:
    """续跑、回归和导出共用原生复核口径；不执行工具或探测环境。"""
    evidence = result.simulation
    bundle = manifest.rtl_bundle
    if (result.stage != visibility or evidence is None or result.rtl_checksum != manifest.rtl.checksum
            or profile.design != manifest.design or profile.verification_package != manifest.verification_package
            or (profile.verification_package != "legacy" and bundle is None)
            or (bundle is not None and (result.bundle_digest != bundle.digest
                or bundle.top != profile.top
                or bundle.entry != manifest.rtl
                or bundle.parameters != profile.parameter_values
                or manifest.parameters != profile.parameter_values))):
        raise SimulationResultError("仿真缺少匹配的完整候选身份")
    suites = profile.suites(visibility)
    entries = (evidence, *evidence.additional_suites)
    if len(entries) != len(suites):
        raise SimulationResultError("仿真suite不完整")
    if require_passed and result.status != "PASSED":
        raise SimulationResultError("仿真阶段未通过")
    for entry, suite in zip(entries, suites, strict=True):
        expected = None
        if bundle is not None:
            if (entry.bundle_digest != bundle.digest or entry.verification_digest != manifest.verification_digest
                    or entry.suite != suite.module or entry.expected_test_ids != suite.test_ids
                    or len(entry.test_ids) != len(suite.test_ids) or set(entry.test_ids) != set(suite.test_ids)):
                raise SimulationResultError("仿真suite身份或库存不匹配")
            assertions = next((item.checksum for item in manifest.files if item.role == "formal_assertions"), None)
            expected = {"design": profile.design, "top": bundle.top,
                "verification_package": profile.verification_package, "parameters": bundle.parameters,
                "suite": suite.module, "visibility": visibility, "bundle_digest": bundle.digest,
                "verification_digest": manifest.verification_digest, "seed": manifest.configuration.seed,
                "coverage": False, "trace": manifest.configuration.trace_format,
                "timeout_s": manifest.configuration.timeout_s, "assertions": manifest.configuration.assertions,
                "assertions_checksum": assertions if manifest.configuration.assertions else None}
        _, execution, configuration = validate_archived_simulation(store=store,
            results_xml=entry.results_xml, execution_ref=entry.execution,
            expected_counts=(entry.tests, entry.failures, entry.skipped), expected_tests=suite.expected_tests,
            exit_code=entry.exit_code, timed_out=entry.timed_out, suite=suite.module,
            expected_ids=suite.test_ids, configuration_ref=entry.run_configuration,
            expected_configuration=expected, require_bound_configuration=bundle is not None)
        if require_passed and (not entry.passed or not execution.ok):
            raise SimulationResultError("原生仿真证据未通过")
        if reuse and bundle is not None:
            actual = configuration.get("actual_build_environment")
            known_tools = {tool.name: tool.version_output for tool in manifest.environment.tools}
            if (not manifest.environment.complete or not isinstance(actual, dict)
                    or actual.get("isolation") != manifest.environment.isolation
                    or not isinstance(actual.get("tools"), dict)
                    or any(actual["tools"].get(name) != known_tools.get(name)
                           for name in ("verilator", "cocotb", "make", "cxx"))):
                raise SimulationResultError("实际构建环境未知或与复用身份不符")
            if manifest.environment.isolation == "docker":
                image = str(actual.get("image", ""))
                digest = str(manifest.environment.image_digest or "").removeprefix("sha256:")
                if not digest or not (image == "sha256:" + digest or image.endswith("@sha256:" + digest)):
                    raise SimulationResultError("实际镜像缺少可核验digest，不允许复用")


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

    def target(self, visibility: Visibility, suite: TestSuite | None = None) -> SimulationTarget:
        suite = suite or self._profile.suite(visibility)
        if suite not in self._profile.suites(visibility):
            raise ConfigurationError("测试suite不属于当前Profile")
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
        bundle: RTLBundle | None = None, verification_files: tuple[Path, ...] = (),
        verification_digest: str | None = None,
    ) -> SimulationOutcome:
        suites = self._profile.suites(visibility)
        if self._profile.verification_package != "legacy" and bundle is None:
            raise ConfigurationError("增强验证包必须绑定完整工程及参数")
        evidences: list[SimulationEvidenceV2] = []
        artifacts: list[ArtifactRef] = []
        for suite in suites:
            target = self.target(visibility, suite)
            kwargs = ({} if bundle is None else {
                "bundle": bundle, "verification_package": self._profile.verification_package,
                "verification_files": verification_files, "verification_digest": verification_digest,
            })
            run = self._runner.run(
                run_id=run_id, rtl=self.relative_rtl(rtl_path), seed=self._options.seed,
                expected_tests=target.expected_tests, timeout_s=self._options.timeout_s,
                waves=self._waves, testbench=target.testbench, coverage=False,
                assertions=self.assertion_path(), **kwargs,
            )
            if bundle is not None and run.bundle_digest != bundle.digest:
                raise SimulationResultError("真实执行缺少匹配的完整工程身份")
            evidence, refs = self._evidence(
                run_id, run, visibility=visibility, expected_tests=target.expected_tests,
                suite=suite.module if bundle is not None or len(suites) > 1 else None,
                expected_test_ids=suite.test_ids,
                verification_digest=verification_digest,
            )
            evidences.append(evidence)
            artifacts.extend(refs)
        evidence = SimulationEvidenceV2.model_validate({
            **evidences[0].model_dump(mode="python"), "additional_suites": tuple(evidences[1:]),
        })
        return SimulationOutcome(visibility=visibility, evidence=evidence, artifacts=tuple(artifacts))

    def coverage(self, *, run_id: str, rtl_path: Path, bundle: RTLBundle | None = None,
                 verification_files: tuple[Path, ...] = (),
                 verification_digest: str | None = None) -> CoverageOutcome:
        """全部公开 suite 串行执行；转换或证据失败保留条目，执行与质量独立。"""
        if self._profile.verification_package != "legacy" and bundle is None:
            raise ConfigurationError("增强覆盖率执行必须绑定完整工程")
        kwargs = ({} if bundle is None else {
            "bundle": bundle, "verification_package": self._profile.verification_package,
            "verification_files": verification_files, "verification_digest": verification_digest,
        })
        suites: list[CoverageSuiteEvidence] = []
        reports: list[CoverageReport | None] = []
        artifacts: list[ArtifactRef] = []
        for suite in self._profile.suites("visible"):
            target = self.target("visible", suite)
            refs: list[ArtifactRef] = []
            sim = None
            report = None
            report_ref = None
            reason = None
            status = "ERROR"
            try:
                run = self._runner.run(
                    run_id=run_id, rtl=self.relative_rtl(rtl_path), seed=self._options.seed,
                    expected_tests=target.expected_tests, timeout_s=self._options.timeout_s,
                    waves=False, testbench=target.testbench, coverage=True, assertions=None, **kwargs,
                )
                directory = run.results_path.parent
                refs.extend(run.coverage_artifacts or archive_coverage(
                    self._store, run_id=run_id, directory=directory,
                    name_prefix=artifact_name(self._profile.design, "v2", "coverage", suite.module),
                ))
                if bundle is not None and run.bundle_digest != bundle.digest:
                    raise SimulationResultError("覆盖率执行缺少匹配的完整工程身份")
                sim, sim_refs = self._evidence(
                    run_id, run, visibility="visible", expected_tests=target.expected_tests,
                    suite=suite.module, expected_test_ids=suite.test_ids,
                    verification_digest=verification_digest, coverage_run=True,
                )
                refs.extend(sim_refs)
                if bundle is not None:
                    configuration = json.loads(self._store.read_bytes(run.run_configuration))
                    if configuration.get("coverage") is not True or configuration.get("trace") != "none":
                        raise SimulationResultError("覆盖率执行配置不是无波形 coverage 构建")
                status = "TIMEOUT" if sim.timed_out else "PASSED" if sim.passed else "FAILED"
                reason = None if sim.passed else "COVERAGE_SIMULATION_FAILED"
                if run.coverage_error is not None:
                    reason = run.coverage_error
                else:
                    try:
                        report = parse_coverage(directory / "coverage.info", directory / "toggle.info",
                                                directory / "summary.txt")
                    except CoverageReportError as exc:
                        reason = exc.code
                    if report is not None:
                        report_ref = self._store.put_json(
                            run_id=run_id,
                            name=artifact_name(self._profile.design, "v2", "coverage", suite.module, "parsed"),
                            payload=report.model_dump(mode="json"), kind=ArtifactKind.REPORT,
                            filename="coverage_report.json",
                        )
                        refs.append(report_ref)
            except ChipDesignError as exc:
                sim = None
                report = None
                report_ref = None
                status = {"NOT_INSTALLED": "NOT_INSTALLED", "LICENSE_UNAVAILABLE": "LICENSE_UNAVAILABLE",
                          "UNSUPPORTED": "UNSUPPORTED", "ISOLATION_UNAVAILABLE": "BLOCKED"}.get(exc.code, "ERROR")
                if exc.context.get("timed_out") is True:
                    status = "TIMEOUT"
                reason = exc.code
                for payload in exc.context.get("artifacts", ()):
                    ref = ArtifactRef.model_validate(payload)
                    if ref.run_id != run_id:
                        raise ConfigurationError("覆盖失败产物不属于本次运行") from exc
                    refs.append(ref)
            if reason is not None:
                error_ref = self._store.put_json(
                    run_id=run_id,
                    name=artifact_name(self._profile.design, "v2", "coverage", suite.module, "assessment"),
                    payload={"schema_version": 3, "suite": suite.module, "status": status, "reason_code": reason},
                    kind=ArtifactKind.REPORT, filename="coverage_assessment.json",
                )
                refs.append(error_ref)
            unique = tuple({(ref.uri, ref.checksum): ref for ref in refs}.values())
            artifacts.extend(unique)
            reports.append(report)
            suites.append(CoverageSuiteEvidence(
                suite=suite.module, expected_tests=suite.expected_tests, expected_test_ids=suite.test_ids,
                status=status, reason_code=reason, simulation=sim,
                measurement_status="evaluated" if report is not None else "unknown",
                line=None if report is None else report.line, toggle=None if report is None else report.toggle,
                report=report_ref, artifacts=unique,
            ))
        primary = suites[0]
        sim = primary.simulation
        functional = None if sim is None else sim.functional
        quality = assess_coverage(tuple(reports), self._options.coverage_policy,
                                  functional_complete=functional is not None and functional.status == "evaluated",
                                  functional_total=0 if functional is None else functional.mandatory_total,
                                  functional_hit=None if functional is None else functional.hit)
        evidence = CoverageEvidenceV2(
            schema_version=3, results_xml=None if sim is None else sim.results_xml,
            execution=None if sim is None else sim.execution, line=primary.line, toggle=primary.toggle,
            tests=0 if sim is None else sim.tests, failures=0 if sim is None else sim.failures,
            skipped=0 if sim is None else sim.skipped, expected_tests=primary.expected_tests,
            exit_code=-1 if sim is None else sim.exit_code, timed_out=False if sim is None else sim.timed_out,
            execution_passed=all(suite.status == "PASSED" for suite in suites),
            policy=self._options.coverage_policy, quality=quality, suites=tuple(suites),
            bundle_digest=None if bundle is None else bundle.digest,
            verification_digest=verification_digest,
        )
        return CoverageOutcome(evidence=evidence, report=reports[0], artifacts=tuple(artifacts))

    def mutation(self, *, run_id: str, candidate: RTLBundle, policy: MutationPolicy,
                 verification_files: tuple[Path, ...], verification_digest: str,
                 specification_digest: str, environment_digest: str, environment_known: bool) -> MutationEvidence:
        """固定工具入口；原始控制/变异证据只进入未公开的子命名空间。"""
        from app.tools.eda.mutation import MutationRunner

        return MutationRunner(self._runner, self._store, root=self._root, profile=self._profile,
                              seed=self._options.seed, timeout_s=self._options.timeout_s).run(
            run_id=run_id, candidate=candidate, policy=policy,
            verification_files=verification_files, verification_digest=verification_digest,
            specification_digest=specification_digest, environment_digest=environment_digest,
            environment_known=environment_known,
        )

    def golden_control(self, *, run_id: str, verification_files: tuple[Path, ...],
                       verification_digest: str) -> tuple[RTLBundle, tuple[SimulationOutcome, ...]]:
        """新包 Golden 的全部公开/隐藏控制；原始证据归档但私有诊断不返回 prompt。"""
        if self._profile.verification_package == "legacy":
            raise ConfigurationError("完整 Golden 控制入口只适用于版本化增强包")
        bundle = store_registered_bundle(
            self._store, run_id, root=self._root, top=self._profile.top,
            entry=self._profile.golden_rtl, sources=self._profile.golden_sources,
            parameters=self._profile.parameter_values,
        )
        outcomes = tuple(self.run(
            run_id=run_id, rtl_path=self._store.path_of(bundle.entry), visibility=visibility,
            attempt=0, bundle=bundle, verification_files=verification_files,
            verification_digest=verification_digest,
        ) for visibility in ("visible", "hidden"))
        return bundle, outcomes

    def control(self, *, run_id: str, verification_files: tuple[Path, ...] = (),
                verification_digest: str | None = None) -> ControlRun:
        """golden RTL + 同一可见测试台的对照运行（用于失败归因）。"""
        if self._profile.verification_package != "legacy":
            if verification_digest is None:
                return ControlRun(ran=False, passed=False, detail="增强 Golden 控制缺少验证依赖身份")
            try:
                _, outcomes = self.golden_control(run_id=run_id, verification_files=verification_files,
                                                  verification_digest=verification_digest)
            except ChipDesignError:
                return ControlRun(ran=False, passed=False, detail="增强 Golden 控制没有完整可信的执行证据")
            return ControlRun(ran=True, passed=all(outcome.passed for outcome in outcomes),
                              detail="增强 Golden 全部登记公开/隐藏 suite 的聚合控制结论；私有诊断不公开")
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
        suite: str | None = None,
        expected_test_ids: tuple[str, ...] = (),
        verification_digest: str | None = None,
        coverage_run: bool = False,
    ) -> tuple[SimulationEvidenceV2, tuple[ArtifactRef, ...]]:
        execution_path = run.results_path.parent / "execution.json"
        if not execution_path.is_file():
            raise SimulationResultError(
                "仿真执行报告缺失，不能证明本次工具调用", path=str(execution_path)
            )
        execution_ref = self._store.put_file(
            run_id=run_id,
            name=artifact_name(self._profile.design, "v2", visibility, suite or "", "execution"),
            source=execution_path,
            kind=ArtifactKind.REPORT,
            media_type="application/json",
            filename="execution.json",
        )
        inventory = ()
        if expected_test_ids:
            if suite is None:
                raise SimulationResultError("增强执行缺少登记 suite 标识")
            inventory = validate_test_inventory(run.results_path, suite=suite, expected_ids=expected_test_ids)
        if run.bundle_digest is not None:
            if run.run_configuration is None or verification_digest is None:
                raise SimulationResultError("多文件执行缺少实际配置或验证依赖身份")
            configuration = json.loads(self._store.read_bytes(run.run_configuration))
            expected = {"design": self._profile.design, "verification_package": self._profile.verification_package,
                        "parameters": self._profile.parameter_values, "suite": suite,
                        "visibility": visibility, "seed": self._options.seed,
                        "bundle_digest": run.bundle_digest, "verification_digest": verification_digest,
                        "timeout_s": self._options.timeout_s,
                        "assertions": False if coverage_run else self._options.assertions,
                        "coverage": coverage_run,
                        "trace": "none" if coverage_run else self._options.trace_format}
            if any(configuration.get(key) != value for key, value in expected.items()):
                raise SimulationResultError("归档执行配置与登记 suite 或工程身份不一致")
        functional = None
        if (
            visibility == "visible"
            and suite == self._profile.visible.module
            and self._profile.scene_manifest is not None
        ):
            if run.bundle_digest is None or verification_digest is None:
                raise SimulationResultError("增强 functional 解析缺少工程或验证依赖身份")
            scene_path = self._root / self._profile.scene_manifest
            functional = parse_functional_coverage(
                None if run.functional_coverage is None else self._store.path_of(run.functional_coverage),
                manifest=load_scene_manifest(scene_path), manifest_checksum=content_digest(scene_path.read_bytes()),
                bundle_digest=run.bundle_digest, verification_digest=verification_digest,
                parameters=self._profile.parameter_values, seed=self._options.seed,
                report_ref=run.functional_coverage,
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
            cycle_trace=run.cycle_trace,
            failure_window_error=run.failure_window_error,
            cycle_trace_error=run.cycle_trace_error,
            waveform=run.summary.waveform,
            suite=suite,
            test_ids=inventory, expected_test_ids=expected_test_ids,
            run_configuration=run.run_configuration, verification_digest=verification_digest,
            bundle_digest=run.bundle_digest,
            functional_coverage=run.functional_coverage,
            functional=functional,
        )
        artifacts: list[ArtifactRef] = [evidence.results_xml, execution_ref]
        if run.summary.log is not None:
            artifacts.append(run.summary.log)
        if run.summary.waveform is not None:
            artifacts.append(run.summary.waveform)
        if run.failure_window is not None:
            artifacts.append(run.failure_window)
        if run.cycle_trace is not None:
            artifacts.append(run.cycle_trace)
        if run.run_configuration is not None:
            artifacts.append(run.run_configuration)
        if run.functional_coverage is not None:
            artifacts.append(run.functional_coverage)
        return evidence, tuple(artifacts)
