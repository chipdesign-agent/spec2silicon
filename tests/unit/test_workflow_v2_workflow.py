"""v2 工作流（spec → design → verify → debug）的单元测试定义。

全部使用假适配器，不启动 make / verilator / cocotb：
* ``FakeLinter`` 只回一条日志 Artifact；
* ``FakeSimulation`` 用真实 JUnit 形态的 results.xml 文本构造证据（计数决定 PASS/FAIL）；
* ``FakeDesigner`` / ``FakeDebugger`` 只产出文本，落盘仍走真实服务层。

覆盖的运行期契约：交付门禁要求所有阶段绑定同一候选 RTL；隐藏测试失败不回喂模型；
测试台归因与预算耗尽都不调用模型；未接入的可选阶段显式失败。
"""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.agent.failure_classifier import ControlRun
from app.agent.v2.debugger import DebugPatch
from app.agent.v2.designer import CandidateRTL
from app.agent.v2.llm import build_v2_llm
from app.errors import (
    ConfigurationError,
    InvalidRequestError,
    LLMUnavailableError,
    UnsupportedToolError,
)
from app.models.artifacts import ArtifactRef
from app.models.coverage import CoverageMetric
from app.models.enums import ArtifactKind, LLMMode
from app.models.results import LintSummary
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2.dependencies import EnvironmentIdentity
from app.workflow.v2.eda import EdaOutcome
from app.workflow.v2.graph import WorkflowResultV2, run_workflow_v2
from app.workflow.v2.registry import TestSuite, get_design_profile
from app.workflow.v2.schemas import (
    ArtifactRTLInput,
    CoverageEvidenceV2,
    GeneratedRTLInput,
    ResumeRequestV2,
    SimulationEvidenceV2,
    WorkflowOptionsV2,
    WorkflowRequestV2,
)
from app.workflow.v2.services import (
    ResumePlanV2,
    WorkflowServicesV2,
    build_services,
    prepare_resume,
)
from app.workflow.v2.simulation import CocotbSimulation, SimulationOutcome

ROOT = repository_root()
DESIGN = "fifo"
CANDIDATES = Path("candidates")

_RTL_V1 = """module fifo #(
    parameter int DATA_WIDTH = 8,
    parameter int DEPTH = 16
) (
    input  logic                  clk,
    input  logic                  rst,
    input  logic                  wr_en,
    input  logic                  rd_en,
    input  logic [DATA_WIDTH-1:0] din,
    output logic [DATA_WIDTH-1:0] dout,
    output logic                  full,
    output logic                  empty
);
    assign dout  = '0;
    assign full  = 1'b0;
    assign empty = 1'b1;
endmodule
"""

_RTL_V2 = _RTL_V1.replace("assign empty = 1'b1;", "assign empty = ~full;")


def _results_xml(tests: int, failures: int) -> str:
    cases = []
    for index in range(tests):
        if index < failures:
            cases.append(
                f'<testcase name="t{index}"><failure message="mismatch {index}"/></testcase>'
            )
        else:
            cases.append(f'<testcase name="t{index}"/>')
    return (
        f'<testsuite tests="{tests}" failures="{failures}" errors="0" skipped="0">'
        + "".join(cases)
        + "</testsuite>"
    )


class FakeDesigner:
    def __init__(self, text: str = _RTL_V1) -> None:
        self.calls = 0
        self._text = text

    def design(self, *, spec, attempt: int) -> CandidateRTL:
        self.calls += 1
        return CandidateRTL(text=self._text, source="fake-designer", rationale=f"attempt={attempt}")


class FakeDebugger:
    def __init__(self, text: str = _RTL_V2, *, accepted: bool = True) -> None:
        self.calls = 0
        self.last: dict[str, object] = {}
        self._text = text
        self._accepted = accepted

    def repair(self, **_: object) -> DebugPatch:
        self.calls += 1
        self.last = dict(_)
        if not self._accepted:
            return DebugPatch(
                accepted=False,
                rationale="fake rejection",
                rejection_code="SEARCH_NOT_FOUND",
                feedback="PATCH_REJECTED: SEARCH_NOT_FOUND",
            )
        return DebugPatch(accepted=True, rationale="fake patch accepted", candidate_text=self._text)


class FakeEdaStages:
    """只实现 coverage / synth：用来验证续跑收窄后究竟调了哪些阶段。"""

    def __init__(self, store: ArtifactStore, *, profile, run_id: str) -> None:
        self._store = store
        self._profile = profile
        self._run_id = run_id
        self.calls: list[str] = []

    def coverage(self, rtl: ArtifactRef) -> EdaOutcome:
        self.calls.append("coverage")
        expected = self._profile.suite("visible").expected_tests
        results = self._store.put_text(
            run_id=self._run_id,
            name="fake_coverage_results",
            text=_results_xml(expected, 0),
            kind=ArtifactKind.RESULTS_XML,
            media_type="application/xml",
            filename="results.xml",
        )
        execution = self._store.put_json(
            run_id=self._run_id,
            name="fake_coverage_execution",
            payload={"command": "fake", "exit_code": 0},
            kind=ArtifactKind.REPORT,
            filename="coverage_execution.json",
        )
        evidence = CoverageEvidenceV2(
            results_xml=results,
            execution=execution,
            line=CoverageMetric(hit=3, total=4),
            toggle=CoverageMetric(hit=1, total=2),
            tests=expected,
            failures=0,
            skipped=0,
            expected_tests=expected,
            exit_code=0,
            timed_out=False,
        )
        return EdaOutcome(
            stage="coverage",
            status="PASSED",
            reason_code=None,
            artifacts=(results, execution),
            evidence=evidence,
            detail={"message": "fake coverage"},
        )

    def synth(self, rtl: ArtifactRef) -> EdaOutcome:
        self.calls.append("synth")
        return EdaOutcome(
            stage="synth",
            status="NOT_INSTALLED",
            reason_code="SYNTH_NOT_INSTALLED",
            artifacts=(),
            evidence=None,
            detail={"message": "缺少综合工具"},
        )


class FakeLinter:
    def __init__(self, *, clean: bool = True) -> None:
        self.calls = 0
        self._clean = clean

    def lint(
        self, *, run_id: str, store: ArtifactStore, design: str, rtl, timeout_s=None
    ) -> LintSummary:
        self.calls += 1
        log = store.put_text(
            run_id=run_id,
            name="fake_lint_log",
            text="%Warning: none\n",
            kind=ArtifactKind.LOG,
            filename="lint.log",
        )
        return LintSummary(
            run_id=run_id,
            design=design,
            rtl=Path(rtl).name,
            exit_code=0 if self._clean else 1,
            error_count=0 if self._clean else 1,
            log=log,
        )


class FakeSimulation:
    """按可见性回放预设的 PASS/FAIL 序列；证据仍是真实形态的 XML + 执行报告。"""

    def __init__(
        self,
        store: ArtifactStore,
        *,
        profile,
        visible: list[bool],
        hidden: list[bool],
        control: ControlRun,
        window: bool = False,
    ) -> None:
        self._store = store
        self._profile = profile
        self._plans = {"visible": list(visible), "hidden": list(hidden)}
        self._calls = {"visible": 0, "hidden": 0}
        self._control = control
        self._window = window
        self.control_calls = 0
        self.rounds: list[tuple[str, bool, str, int]] = []

    def run(
        self, *, run_id: str, rtl_path: Path, visibility: str, attempt: int
    ) -> SimulationOutcome:
        index = self._calls[visibility]
        self._calls[visibility] += 1
        plan = self._plans[visibility]
        passed = plan[min(index, len(plan) - 1)]
        expected = self._profile.suite(visibility).expected_tests
        failures = 0 if passed else 1
        results = self._store.put_text(
            run_id=run_id,
            name=f"fake_{visibility}_results",
            text=_results_xml(expected, failures),
            kind=ArtifactKind.RESULTS_XML,
            media_type="application/xml",
            filename="results.xml",
        )
        execution = self._store.put_json(
            run_id=run_id,
            name=f"fake_{visibility}_execution",
            payload={"command_key": "make.run", "argv": ["make", "run"],
                     "exit_code": 0, "duration_s": 0.0},
            kind=ArtifactKind.REPORT,
            filename="execution.json",
        )
        window_ref = None
        if self._window and not passed:
            window_ref = self._store.put_json(
                run_id=run_id,
                name=f"fake_{visibility}_window",
                payload={
                    "schema_version": 1,
                    "visibility": visibility,
                    "source": "test_recorder",
                    "failure_kind": "SIMULATION_MISMATCH",
                    "samples": [
                        {"cycle": cycle, "domain": "main", "signals": {
                            "clk": 1, "rst": 0, "wr_en": 1, "din": 3,
                            "full": 0, "empty": 1, "count": 2, "internal_mem": 1,
                        }}
                        for cycle in (4, 5)
                    ],
                    "failure_cycle": 5,
                },
                kind=ArtifactKind.REPORT,
                filename="failure_context.json",
            )
        evidence = SimulationEvidenceV2(
            results_xml=results,
            execution=execution,
            tests=expected,
            failures=failures,
            skipped=0,
            expected_tests=expected,
            exit_code=0,
            timed_out=False,
            failure_window=window_ref,
        )
        self.rounds.append((visibility, evidence.passed, Path(rtl_path).name, attempt))
        return SimulationOutcome(
            visibility=visibility,  # type: ignore[arg-type]
            evidence=evidence,
            artifacts=(results, execution) + ((window_ref,) if window_ref else ()),
        )

    def control(self, *, run_id: str, verification_files: tuple[Path, ...] = (),
                verification_digest: str | None = None) -> ControlRun:
        # legacy 包没有增强验证闭包，服务层传空 files / None digest；夹具只需回放预设结果。
        self.control_calls += 1
        return self._control


def _request(*, max_debug_attempts: int = 2, **options: object) -> WorkflowRequestV2:
    return WorkflowRequestV2(
        design=DESIGN,
        requirement="生成 8 位宽、深度 16 的同步 FIFO，并保证满/空标志与读写接受条件正确",
        rtl=GeneratedRTLInput(),
        options=WorkflowOptionsV2(max_debug_attempts=max_debug_attempts, **options),  # type: ignore[arg-type]
    )


def _services(
    tmp_path: Path,
    *,
    request: WorkflowRequestV2,
    simulation: FakeSimulation,
    designer: FakeDesigner | None = None,
    debugger: FakeDebugger | None = None,
    linter: FakeLinter | None = None,
    store: ArtifactStore | None = None,
    profile=None,
    run_id: str = "v2-test-0001",
    eda=None,
) -> WorkflowServicesV2:
    profile = profile or get_design_profile(DESIGN, root=ROOT)
    store = store or ArtifactStore(tmp_path / "artifacts")
    return WorkflowServicesV2(
        run_id=run_id,
        root=ROOT,
        store=store,
        example_dir=ROOT / "examples" / DESIGN,
        candidates_dir=tmp_path / CANDIDATES,
        profile=profile,
        request=request,
        options=request.options,
        environment=EnvironmentIdentity(),
        llm=None,
        llm_label="fake",
        linter=linter or FakeLinter(),  # type: ignore[arg-type]
        simulation=simulation,  # type: ignore[arg-type]
        designer=designer or FakeDesigner(),  # type: ignore[arg-type]
        debugger=debugger or FakeDebugger(),  # type: ignore[arg-type]
        eda=eda,  # type: ignore[arg-type]
    )


def _simulation(
    store: ArtifactStore,
    *,
    profile,
    visible: list[bool],
    hidden: list[bool] | None = None,
    control: ControlRun | None = None,
    window: bool = False,
) -> FakeSimulation:
    return FakeSimulation(
        store,
        profile=profile,
        visible=visible,
        hidden=[True] if hidden is None else hidden,
        control=control or ControlRun(ran=True, passed=True, detail="golden 通过"),
        window=window,
    )


def _run(
    tmp_path: Path,
    *,
    visible: list[bool],
    hidden: list[bool] | None = None,
    control: ControlRun | None = None,
    designer: FakeDesigner | None = None,
    debugger: FakeDebugger | None = None,
    linter: FakeLinter | None = None,
    max_debug_attempts: int = 2,
    window: bool = False,
) -> tuple[FakeSimulation, object]:
    request = _request(max_debug_attempts=max_debug_attempts)
    profile = get_design_profile(DESIGN, root=ROOT)
    store = ArtifactStore(tmp_path / "artifacts")
    simulation = _simulation(
        store, profile=profile, visible=visible, hidden=hidden, control=control, window=window
    )
    services = _services(
        tmp_path,
        request=request,
        simulation=simulation,
        designer=designer,
        debugger=debugger,
        linter=linter,
        store=store,
        profile=profile,
    )
    return simulation, run_workflow_v2(request, services=services)


# --------------------------------------------------------------------------- 闭环


def test_first_round_pass_binds_every_stage_to_one_candidate(tmp_path: Path) -> None:
    simulation, result = _run(tmp_path, visible=[True])

    report = result.report
    assert report.status == "PASSED"
    assert report.simulation_status == "PASSED"
    assert report.signoff is False
    latest = report.final_stages()
    assert set(latest) == {"spec", "design", "lint", "visible", "hidden"}
    assert report.rtl is not None
    for name in ("design", "lint", "visible", "hidden"):
        assert latest[name].status == "PASSED"
        assert latest[name].rtl_checksum == report.rtl.checksum
        assert latest[name].attempt == 0
    assert simulation.control_calls == 0
    assert [row[0] for row in simulation.rounds] == ["visible", "hidden"]


def test_visible_failure_retries_with_debug_candidate(tmp_path: Path) -> None:
    designer = FakeDesigner()
    debugger = FakeDebugger()
    simulation, result = _run(
        tmp_path, visible=[False, True], designer=designer, debugger=debugger
    )

    report = result.report
    assert report.status == "PASSED"
    assert report.simulation_status == "PASSED"
    latest = report.final_stages()
    assert latest["design"].attempt == 1
    assert latest["lint"].attempt == 1
    assert latest["visible"].attempt == 1
    assert latest["hidden"].attempt == 1
    assert latest["debug"].attempt == 0
    assert latest["debug"].status == "PASSED"
    assert report.rtl is not None
    for name in ("design", "lint", "visible", "hidden"):
        assert latest[name].rtl_checksum == report.rtl.checksum
    assert designer.calls == 1
    assert debugger.calls == 1
    assert simulation.control_calls == 1
    assert [row[0] for row in simulation.rounds] == ["visible", "visible", "hidden"]


def test_hidden_failure_never_feeds_the_model(tmp_path: Path) -> None:
    debugger = FakeDebugger()
    _, result = _run(tmp_path, visible=[True], hidden=[False], debugger=debugger)

    report = result.report
    assert report.status == "FAILED"
    assert report.simulation_status == "FAILED"
    latest = report.final_stages()
    assert latest["visible"].status == "PASSED"
    assert latest["hidden"].status == "FAILED"
    assert "debug" not in latest
    assert debugger.calls == 0


def test_testbench_attribution_blocks_debug(tmp_path: Path) -> None:
    debugger = FakeDebugger()
    _, result = _run(
        tmp_path,
        visible=[False],
        debugger=debugger,
        control=ControlRun(ran=True, passed=False, detail="golden 同样失败"),
    )

    assert result.status == "FAILED"
    latest = result.report.final_stages()
    assert latest["debug"].status == "BLOCKED"
    assert latest["debug"].reason_code == "DEBUG_TESTBENCH"
    assert debugger.calls == 0


def test_zero_budget_records_no_model_call(tmp_path: Path) -> None:
    designer = FakeDesigner()
    debugger = FakeDebugger()
    _, result = _run(
        tmp_path,
        visible=[False],
        max_debug_attempts=0,
        designer=designer,
        debugger=debugger,
    )

    assert result.status == "FAILED"
    latest = result.report.final_stages()
    assert latest["debug"].status == "FAILED"
    assert latest["debug"].reason_code == "DEBUG_BUDGET_EXHAUSTED"
    assert designer.calls == 1
    assert debugger.calls == 0


# --------------------------------------------------------------------------- 装配边界


def test_optional_coverage_stage_is_wired_without_generation(tmp_path: Path) -> None:
    """覆盖率已接通：装配服务但不触模型，也不执行任何工具。"""
    store = ArtifactStore(tmp_path / "artifacts")
    rtl = store.put_text(
        run_id="v2-test-0001",
        name="fifo_v2_rtl",
        text=_RTL_V1,
        kind=ArtifactKind.RTL,
        media_type="text/x-systemverilog",
        filename="fifo.sv",
    )
    request = WorkflowRequestV2(
        design=DESIGN,
        requirement="对既有 8 位宽、深度 16 的同步 FIFO 做覆盖率统计，不重新生成 RTL",
        rtl=ArtifactRTLInput(artifact=rtl),
        options=WorkflowOptionsV2(max_debug_attempts=0, coverage=True),
    )
    services = build_services(request, run_id="v2-test-0001", env={}, root=ROOT, store=store)

    assert services.eda is not None
    assert services.eda.stages() == ("coverage",)
    assert "coverage" in services.options.required_stages()


def test_fst_trace_is_rejected(tmp_path: Path) -> None:
    profile = get_design_profile(DESIGN, root=ROOT)
    request = _request(trace_format="fst")
    simulation = FakeSimulation(
        ArtifactStore(tmp_path / "artifacts"),
        profile=profile,
        visible=[True],
        hidden=[True],
        control=ControlRun(ran=True, passed=True),
    )
    services = _services(tmp_path, request=request, simulation=simulation)
    with pytest.raises(UnsupportedToolError):
        CocotbSimulation(
            object(),  # type: ignore[arg-type]
            services.store,
            root=ROOT,
            example_dir=ROOT / "examples" / DESIGN,
            profile=profile,
            options=request.options,
        )


def test_visibility_must_match_registered_path(tmp_path: Path) -> None:
    profile = get_design_profile(DESIGN, root=ROOT)
    mislabelled = TestSuite(
        visibility="hidden",
        path=f"examples/{DESIGN}/verification/{DESIGN}_hidden_test.py",
        module=f"{DESIGN}_hidden_test",
        expected_tests=3,
    )
    broken = profile.model_copy(update={"hidden": mislabelled})

    class _NeverRun:
        def run(self, **_: object):  # pragma: no cover - 不应被调用
            raise AssertionError("路径校验失败时不能执行仿真")

    simulation = CocotbSimulation(
        _NeverRun(),  # type: ignore[arg-type]
        ArtifactStore(tmp_path / "artifacts"),
        root=ROOT,
        example_dir=ROOT / "examples" / DESIGN,
        profile=broken,
        options=WorkflowOptionsV2(),
    )
    with pytest.raises(ConfigurationError):
        simulation.target("hidden")


def test_replay_reads_only_the_v2_namespace(tmp_path: Path) -> None:
    base = tmp_path / "records"
    (base / "v2").mkdir(parents=True)
    selection = build_v2_llm({"LLM_MODE": "replay", "LLM_RECORD_DIR": str(base)})
    assert selection.mode is LLMMode.REPLAY
    assert selection.provenance.recording == str(base / "v2")


def test_replay_without_v2_namespace_fails_explicitly(tmp_path: Path) -> None:
    base = tmp_path / "records"
    base.mkdir()
    with pytest.raises(LLMUnavailableError):
        build_v2_llm({"LLM_MODE": "replay", "LLM_RECORD_DIR": str(base)})


# --------------------------------------------------------------------------- 调试上下文


def test_debug_budget_counts_every_attempt_before_exhaustion(tmp_path: Path) -> None:
    """预算 1 时只允许一次模型修复；第二轮失败直接按预算耗尽收口。"""
    debugger = FakeDebugger()
    _, result = _run(
        tmp_path, visible=[False, False], max_debug_attempts=1, debugger=debugger
    )

    assert result.status == "FAILED"
    assert debugger.calls == 1
    latest = result.report.final_stages()
    assert latest["visible"].status == "FAILED"
    assert latest["visible"].attempt == 1
    assert latest["debug"].status == "FAILED"
    assert latest["debug"].reason_code == "DEBUG_BUDGET_EXHAUSTED"


def test_report_artifacts_resolve_to_store_checksums(tmp_path: Path) -> None:
    """报告里每个引用都必须能从存储按 checksum 读回，报告本身也可追溯。"""
    _, result = _run(tmp_path, visible=[True])
    report = result.report
    store = ArtifactStore(tmp_path / "artifacts")

    refs = [report.request, report.specification, report.rtl, report.dependency_manifest]
    for stage in report.final_stages().values():
        refs.extend(stage.artifacts)

    seen: set[str] = set()
    for ref in refs:
        if ref is None or ref.uri in seen:
            continue
        seen.add(ref.uri)
        data = store.read_bytes(ref)  # checksum 不一致会直接抛错
        assert len(data) == ref.size_bytes

    archived = store.read_bytes(result.report_ref)
    assert archived == store.read_bytes(
        next(item for item in store.manifest(result.run_id) if item.name == result.report_ref.name)
    )


def test_visible_failure_context_carries_filtered_window(tmp_path: Path) -> None:
    """失败现场必须是 schema 2 的结构化上下文，且窗口只留登记过的公开信号。"""
    debugger = FakeDebugger()
    _, result = _run(tmp_path, visible=[False, True], debugger=debugger, window=True)

    assert result.report.status == "PASSED"
    assert debugger.calls == 1
    report_text = str(debugger.last.get("failure_report", ""))
    assert "失败窗口" in report_text
    assert "internal_mem" not in report_text
    assert "波形：未采集" in report_text

    store = ArtifactStore(tmp_path / "artifacts")
    payload = json.loads(store.read_bytes(result.state["debug_context"]))
    assert payload["schema_version"] == 2
    assert payload["failure_cycle"] == 5
    kept: set[str] = set()
    for sample in payload["signal_window"]:
        kept.update(sample["signals"])
    assert "internal_mem" not in kept
    assert {"clk", "full", "empty", "count"} <= kept
    assert payload["waveform"]["available"] is False


# --------------------------------------------------------------------------- 阶段级续跑


def _resume_request(
    base: WorkflowResultV2,
    *,
    stage: str,
    rtl: ArtifactRef | None = None,
    options: WorkflowOptionsV2 | None = None,
    eda_stages: tuple[str, ...] | None = None,
) -> WorkflowRequestV2:
    """按 API runner 的规则构造续跑请求：规格一律引用 base 报告。"""
    report = base.report
    assert report.specification is not None and report.rtl is not None
    return WorkflowRequestV2(
        design=DESIGN,
        requirement="沿用 base run 的规格与候选 RTL，只重跑入口阶段及其后",
        rtl=ArtifactRTLInput(artifact=report.rtl if rtl is None else rtl),
        spec_source="artifact",
        spec_artifact=report.specification,
        options=options or WorkflowOptionsV2(max_debug_attempts=2),
        resume=ResumeRequestV2(
            base_run_id=base.run_id,  # type: ignore[arg-type]
            stage=stage,  # type: ignore[arg-type]
            eda_stages=eda_stages,  # type: ignore[arg-type]
        ),
    )


def _resumed_services(
    tmp_path: Path,
    *,
    request: WorkflowRequestV2,
    simulation: FakeSimulation,
    store: ArtifactStore,
    profile,
    run_id: str,
    designer: FakeDesigner | None = None,
    eda=None,
) -> tuple[WorkflowServicesV2, ResumePlanV2]:
    """手动执行续跑装配，等价于 ``build_services`` 的 resume 分支。"""
    assembled = _services(
        tmp_path,
        request=request,
        simulation=simulation,
        designer=designer,
        store=store,
        profile=profile,
        run_id=run_id,
        eda=eda,
    )
    plan = prepare_resume(assembled)
    return replace(assembled, environment=plan.environment, resume_plan=plan), plan


def _passed_base(tmp_path: Path) -> tuple[WorkflowResultV2, ArtifactStore, object]:
    profile = get_design_profile(DESIGN, root=ROOT)
    store = ArtifactStore(tmp_path / "artifacts")
    request = _request()
    services = _services(
        tmp_path,
        request=request,
        simulation=_simulation(store, profile=profile, visible=[True]),
        store=store,
        profile=profile,
        run_id="v2-test-base",
    )
    return run_workflow_v2(request, services=services), store, profile


def test_verify_resume_reuses_base_rtl_and_reruns_only_simulation(tmp_path: Path) -> None:
    """verify 入口：不改 RTL、不重新设计，只重跑公开 + 隐藏仿真并标 partial。"""
    base, store, profile = _passed_base(tmp_path)
    assert base.report.status == "PASSED"

    designer = FakeDesigner()
    simulation = _simulation(store, profile=profile, visible=[True])
    request = _resume_request(base, stage="verify")
    services, plan = _resumed_services(
        tmp_path,
        request=request,
        simulation=simulation,
        designer=designer,
        store=store,
        profile=profile,
        run_id="v2-test-verify",
    )

    result = run_workflow_v2(request, services=services)

    assert result.report.status == "PASSED"
    assert result.report.partial is True
    assert set(result.report.final_stages()) == {"visible", "hidden"}
    assert designer.calls == 0
    assert [row[0] for row in simulation.rounds] == ["visible", "hidden"]
    assert result.report.rtl is not None
    assert result.report.rtl.run_id == "v2-test-verify"
    assert result.report.rtl.checksum == base.report.rtl.checksum  # type: ignore[union-attr]
    resumed = result.report.resumed_from
    assert resumed is not None
    assert (resumed.base_run_id, resumed.stage, resumed.rtl_overridden) == (
        "v2-test-base",
        "verify",
        False,
    )
    assert resumed.base_report.checksum == base.report_ref.checksum
    assert plan.specification.checksum == base.report.specification.checksum  # type: ignore[union-attr]


def test_verify_entry_requires_base_lint_on_the_candidate_rtl(tmp_path: Path) -> None:
    """base 的 lint 没过时，verify 入口必须在装配期就被拒绝。"""
    profile = get_design_profile(DESIGN, root=ROOT)
    store = ArtifactStore(tmp_path / "artifacts")
    base_request = _request()
    base_services = _services(
        tmp_path,
        request=base_request,
        simulation=_simulation(store, profile=profile, visible=[True]),
        linter=FakeLinter(clean=False),
        store=store,
        profile=profile,
        run_id="v2-test-base",
    )
    base = run_workflow_v2(base_request, services=base_services)
    assert base.report.status == "FAILED"
    assert base.report.rtl is not None

    request = _resume_request(base, stage="verify")
    probe = _services(
        tmp_path,
        request=request,
        simulation=_simulation(store, profile=profile, visible=[True]),
        store=store,
        profile=profile,
        run_id="v2-test-verify",
    )
    with pytest.raises(InvalidRequestError, match="lint"):
        prepare_resume(probe)


def test_eda_entry_requires_an_enabled_tool_stage(tmp_path: Path) -> None:
    """eda 入口若一个工具阶段都没启用，续跑没有意义，直接拒绝。"""
    base, store, profile = _passed_base(tmp_path)
    request = _resume_request(base, stage="eda")
    probe = _services(
        tmp_path,
        request=request,
        simulation=_simulation(store, profile=profile, visible=[True]),
        store=store,
        profile=profile,
        run_id="v2-test-eda",
    )
    with pytest.raises(InvalidRequestError, match="eda"):
        prepare_resume(probe)


def test_non_design_entry_rejects_a_replaced_rtl(tmp_path: Path) -> None:
    """换了 RTL 就只能从 design 起跑：lint 与仿真都必须在新候选上重跑。"""
    base, store, profile = _passed_base(tmp_path)
    edited = store.put_text(
        run_id="v2-test-alt",
        name="fifo_rtl_alt",
        text=_RTL_V1 + "\n// edited\n",
        kind=ArtifactKind.RTL,
        filename="fifo.sv",
    )
    request = _resume_request(base, stage="verify", rtl=edited)
    probe = _services(
        tmp_path,
        request=request,
        simulation=_simulation(store, profile=profile, visible=[True]),
        store=store,
        profile=profile,
        run_id="v2-test-verify",
    )
    with pytest.raises(InvalidRequestError, match="design"):
        prepare_resume(probe)


def test_design_entry_accepts_an_edited_rtl_and_flags_the_override(tmp_path: Path) -> None:
    """design 入口允许改写 RTL：不调模型，直接在新候选上重跑 lint + 仿真。"""
    base, store, profile = _passed_base(tmp_path)
    edited = store.put_text(
        run_id="v2-test-alt",
        name="fifo_rtl_alt",
        text=_RTL_V1 + "\n// edited\n",
        kind=ArtifactKind.RTL,
        filename="fifo.sv",
    )
    designer = FakeDesigner()
    simulation = _simulation(store, profile=profile, visible=[True])
    request = _resume_request(base, stage="design", rtl=edited)
    services, _ = _resumed_services(
        tmp_path,
        request=request,
        simulation=simulation,
        designer=designer,
        store=store,
        profile=profile,
        run_id="v2-test-design",
    )

    result = run_workflow_v2(request, services=services)

    assert result.report.status == "PASSED"
    assert set(result.report.final_stages()) == {"design", "lint", "visible", "hidden"}
    assert designer.calls == 0
    assert result.report.rtl is not None
    assert result.report.rtl.checksum == edited.checksum
    resumed = result.report.resumed_from
    assert resumed is not None
    assert (resumed.stage, resumed.rtl_overridden) == ("design", True)


def test_eda_entry_reruns_only_the_selected_tool_stage(tmp_path: Path) -> None:
    """eda 入口 + eda_stages：只跑选中阶段，仿真证据从 base run 读。

    base 开了 coverage 与 synth，synth 在 base 上因工具缺失没通过；续跑只要
    coverage 时不得再拉 synth，也不得因为“本轮没有仿真记录”而全部 BLOCKED。
    """
    profile = get_design_profile(DESIGN, root=ROOT)
    store = ArtifactStore(tmp_path / "artifacts")
    options = WorkflowOptionsV2(max_debug_attempts=2, coverage=True, synth=True)
    base_request = _request(max_debug_attempts=2, coverage=True, synth=True)
    base_eda = FakeEdaStages(store, profile=profile, run_id="v2-test-base")
    base_services = _services(
        tmp_path,
        request=base_request,
        simulation=_simulation(store, profile=profile, visible=[True]),
        store=store,
        profile=profile,
        run_id="v2-test-base",
        eda=base_eda,
    )
    base = run_workflow_v2(base_request, services=base_services)
    assert base.report.status == "FAILED"  # synth 未安装，base 自身仍是失败
    assert base_eda.calls == ["coverage", "synth"]

    eda = FakeEdaStages(store, profile=profile, run_id="v2-test-eda")
    request = _resume_request(
        base, stage="eda", options=options, eda_stages=("coverage",)
    )
    services, plan = _resumed_services(
        tmp_path,
        request=request,
        simulation=_simulation(store, profile=profile, visible=[True]),
        store=store,
        profile=profile,
        run_id="v2-test-eda",
        eda=eda,
    )
    assert plan.eda_stages == ("coverage",)

    result = run_workflow_v2(request, services=services)

    assert eda.calls == ["coverage"]
    assert result.report.status == "PASSED"
    assert set(result.report.final_stages()) == {"coverage"}
    resumed = result.report.resumed_from
    assert resumed is not None
    assert resumed.eda_stages == ("coverage",)
    # 本轮报告不包含 visible/hidden：仿真证据仍属于 base run，不伪造到本次。
    assert result.report.simulation_status == "UNKNOWN"

