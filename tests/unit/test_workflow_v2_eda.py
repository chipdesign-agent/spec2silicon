"""v2 EDA 证据接线的单元测试定义。

全部使用假适配器，不启动 sby / yosys / netlistsvg / OpenROAD / cocotb：
* 证据模型只做结构一致性校验；
* 路由与节点只读 State 里已落盘的阶段报告；
* PDK / 形式环境 / 多时钟 / SVG 清洗都是纯函数或装配期检查。
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import ConfigurationError, ToolNotInstalledError
from app.models.artifacts import ArtifactRef
from app.models.coverage import CoverageMetric
from app.models.enums import ArtifactKind
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.openroad import PDKConfig
from app.tools.eda.probe import EDAEnvironment, ProbeItem
from app.tools.eda.sby import SbyRunner
from app.tools.eda.schematic import strip_css_comments, validate_svg
from app.tools.eda.yosys import SynthReport
from app.workflow.v2.dependencies import EnvironmentIdentity, capture_dependencies
from app.workflow.v2.eda import (
    ENV_PDK_CONFIG,
    EdaOutcome,
    EdaStagesV2,
    formal_environment_from_env,
    materialize_candidate,
    parse_trusted,
    pdk_config_from_env,
)
from app.workflow.v2.nodes import make_eda_node
from app.workflow.v2.registry import get_design_profile, load_registered_spec
from app.workflow.v2.routing import route_after_verification
from app.workflow.v2.schemas import (
    CoverageEvidenceV2,
    SimulationEvidenceV2,
    StageResultV2,
    WorkflowOptionsV2,
    WorkflowRequestV2,
)
from app.workflow.v2.services import WorkflowServicesV2
from app.workflow.v2.state import StageRecordV2

ROOT = repository_root()
RUN_ID = "v2-test-0001"
DESIGN = "fifo"


def _results_xml(tests: int, failures: int = 0) -> str:
    cases = []
    for index in range(tests):
        if index < failures:
            cases.append(f'<testcase name="t{index}"><failure message="mismatch"/></testcase>')
        else:
            cases.append(f'<testcase name="t{index}"/>')
    return (
        f'<testsuite tests="{tests}" failures="{failures}" errors="0" skipped="0">'
        + "".join(cases)
        + "</testsuite>"
    )


def _rtl(store: ArtifactStore) -> ArtifactRef:
    return store.put_text(
        run_id=RUN_ID,
        name="fifo_v2_rtl",
        text="module fifo; endmodule\n",
        kind=ArtifactKind.RTL,
        media_type="text/x-systemverilog",
        filename="fifo.sv",
    )


def _coverage_evidence(store: ArtifactStore) -> CoverageEvidenceV2:
    results = store.put_text(
        run_id=RUN_ID,
        name="coverage_results",
        text=_results_xml(7),
        kind=ArtifactKind.RESULTS_XML,
        media_type="application/xml",
        filename="results.xml",
    )
    execution = store.put_json(
        run_id=RUN_ID,
        name="coverage_execution",
        payload={"command_key": "make.run", "argv": ["make", "run"],
                 "exit_code": 0, "duration_s": 0.0},
        kind=ArtifactKind.REPORT,
        filename="execution.json",
    )
    return CoverageEvidenceV2(
        results_xml=results,
        execution=execution,
        line=CoverageMetric(hit=10, total=12),
        toggle=CoverageMetric(hit=5, total=8),
        tests=7,
        failures=0,
        skipped=0,
        expected_tests=7,
        exit_code=0,
        timed_out=False,
    )


def _request(**options: object) -> WorkflowRequestV2:
    return WorkflowRequestV2(
        design=DESIGN,
        requirement="对 8 位宽、深度 16 的同步 FIFO 做工具证据统计，不改 RTL 行为",
        rtl={"kind": "generate"},
        options=WorkflowOptionsV2(max_debug_attempts=0, **options),  # type: ignore[arg-type]
    )


def _services(
    tmp_path: Path,
    *,
    request: WorkflowRequestV2,
    store: ArtifactStore,
    eda: object,
) -> WorkflowServicesV2:
    profile = get_design_profile(DESIGN, root=ROOT)
    return WorkflowServicesV2(
        run_id=RUN_ID,
        root=ROOT,
        store=store,
        example_dir=ROOT / "examples" / DESIGN,
        candidates_dir=tmp_path / "candidates",
        profile=profile,
        request=request,
        options=request.options,
        environment=EnvironmentIdentity(),
        llm=None,
        llm_label="fake",
        linter=object(),  # type: ignore[arg-type]
        simulation=object(),  # type: ignore[arg-type]
        designer=object(),  # type: ignore[arg-type]
        debugger=object(),  # type: ignore[arg-type]
        eda=eda,  # type: ignore[arg-type]
    )


def _passed_simulation(
    store: ArtifactStore, profile, visibility: str, *, checksum: str, attempt: int = 0
) -> StageResultV2:
    expected = profile.suite(visibility).expected_tests
    results = store.put_text(
        run_id=RUN_ID,
        name=f"{visibility}_results",
        text=_results_xml(expected),
        kind=ArtifactKind.RESULTS_XML,
        media_type="application/xml",
        filename="results.xml",
    )
    execution = store.put_json(
        run_id=RUN_ID,
        name=f"{visibility}_execution",
        payload={"command_key": "make.run", "argv": ["make", "run"],
                 "exit_code": 0, "duration_s": 0.0},
        kind=ArtifactKind.REPORT,
        filename="execution.json",
    )
    evidence = SimulationEvidenceV2(
        results_xml=results,
        execution=execution,
        tests=expected,
        failures=0,
        skipped=0,
        expected_tests=expected,
        exit_code=0,
        timed_out=False,
    )
    return StageResultV2(
        stage=visibility,  # type: ignore[arg-type]
        status="PASSED",
        attempt=attempt,
        rtl_checksum=checksum,
        artifacts=(results, execution),
        simulation=evidence,
    )


class _NeverCalled:
    """任何调用都直接失败：证明被阻断的路径没有启动工具。"""

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"不应调用 {name}")


# --------------------------------------------------------------------------- 证据模型


def test_eda_evidence_must_match_stage_kind(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    evidence = _coverage_evidence(store)

    with pytest.raises(ValidationError):
        StageResultV2(stage="formal", status="FAILED", eda=evidence)


def test_eda_passed_stage_requires_structured_evidence(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    rtl = _rtl(store)

    with pytest.raises(ValidationError):
        StageResultV2(
            stage="coverage", status="PASSED", attempt=0,
            rtl_checksum=rtl.checksum, artifacts=(rtl,),
        )


def test_coverage_evidence_rejects_cross_run_execution(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    results = store.put_text(
        run_id=RUN_ID,
        name="coverage_results",
        text=_results_xml(7),
        kind=ArtifactKind.RESULTS_XML,
        media_type="application/xml",
        filename="results.xml",
    )
    execution = store.put_json(
        run_id="other-run",
        name="coverage_execution",
        payload={"command_key": "make.run", "argv": ["make", "run"],
                 "exit_code": 0, "duration_s": 0.0},
        kind=ArtifactKind.REPORT,
        filename="execution.json",
    )
    with pytest.raises(ValidationError):
        CoverageEvidenceV2(
            results_xml=results, execution=execution,
            line=CoverageMetric(hit=1, total=1), toggle=CoverageMetric(hit=1, total=1),
            tests=7, failures=0, skipped=0, expected_tests=7, exit_code=0, timed_out=False,
        )


# --------------------------------------------------------------------------- 路由


def _record(
    store: ArtifactStore, stage: str, status: str, attempt: int, checksum: str
) -> StageRecordV2:
    report = store.put_json(
        run_id=RUN_ID,
        name=f"{stage}_record",
        payload={"stage": stage},
        kind=ArtifactKind.REPORT,
        filename=f"{stage}.json",
    )
    return StageRecordV2(
        stage=stage, status=status, attempt=attempt,  # type: ignore[arg-type]
        rtl_checksum=checksum, report=report,
    )


def test_route_after_verification_prefers_eda_only_after_hidden_pass(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    checksum = _rtl(store).checksum
    hidden = _record(store, "hidden", "PASSED", 0, checksum)

    assert route_after_verification(
        {"attempt": 0, "history": [hidden], "eda_stages": ("coverage",)}
    ) == "eda"
    assert route_after_verification(
        {"attempt": 0, "history": [hidden], "eda_stages": ()}
    ) == "finalize"

    failed = _record(store, "hidden", "FAILED", 0, checksum)
    assert route_after_verification(
        {"attempt": 0, "history": [failed], "eda_stages": ("coverage",)}
    ) == "finalize"


# --------------------------------------------------------------------------- 节点


def test_eda_node_blocks_all_stages_without_simulation(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    rtl = _rtl(store)
    request = _request()
    services = _services(tmp_path, request=request, store=store, eda=_NeverCalled())

    update = make_eda_node(services)(
        {"attempt": 0, "rtl": rtl, "history": [], "eda_stages": ("coverage", "formal")}
    )

    records = update["history"]
    assert [record.stage for record in records] == ["coverage", "formal"]
    for record in records:
        result, detail = services.read_stage(record)
        assert result.status == "BLOCKED"
        assert result.reason_code == "SIMULATION_NOT_PASSED"
        assert result.rtl_checksum == rtl.checksum
        assert "没有阶段记录" in str(detail["message"])


def test_synth_failure_blocks_schematic_and_backend(tmp_path: Path) -> None:
    class FakeEda:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def synth(self, rtl: ArtifactRef) -> EdaOutcome:
            self.calls.append("synth")
            return EdaOutcome(
                stage="synth", status="NOT_INSTALLED", reason_code="SYNTH_NOT_INSTALLED",
                artifacts=(), evidence=None, detail={"message": "缺少综合工具"},
            )

        def schematic(self, synthesis: SynthReport) -> EdaOutcome:  # pragma: no cover
            raise AssertionError("综合未成功时不能渲染电路图")

        def backend(self, synthesis: SynthReport) -> EdaOutcome:  # pragma: no cover
            raise AssertionError("综合未成功时不能启动后端")

    store = ArtifactStore(tmp_path / "artifacts")
    rtl = _rtl(store)
    profile = get_design_profile(DESIGN, root=ROOT)
    request = _request(synth=True, schematic=True)
    spec = store.put_json(
        run_id=RUN_ID,
        name="fifo_v2_spec",
        payload=load_registered_spec(profile, root=ROOT).model_dump(mode="json"),
        kind=ArtifactKind.SPEC,
        filename="spec.json",
    )
    # EDA 门禁要求候选依赖清单独全：与真实工作流一样先冻结依赖再进工具阶段。
    manifest = store.put_json(
        run_id=RUN_ID,
        name="fifo_v2_dependencies",
        payload=capture_dependencies(
            profile=profile, specification=spec, rtl=rtl,
            options=request.options, store=store, root=ROOT,
        ).model_dump(mode="json"),
        kind=ArtifactKind.REPORT,
        filename="dependencies.json",
    )
    eda = FakeEda()
    services = _services(tmp_path, request=request, store=store, eda=eda)
    history = [
        services.record(
            _passed_simulation(store, profile, "visible", checksum=rtl.checksum)
        ),
        services.record(
            _passed_simulation(store, profile, "hidden", checksum=rtl.checksum)
        ),
    ]

    update = make_eda_node(services)(
        {
            "attempt": 0,
            "rtl": rtl,
            "history": history,
            "eda_stages": ("synth", "schematic"),
            "dependency_manifest": manifest,
        }
    )

    assert eda.calls == ["synth"]
    results = [services.read_stage(record)[0] for record in update["history"]]
    assert [result.stage for result in results] == ["synth", "schematic"]
    assert results[0].status == "NOT_INSTALLED"
    assert results[1].status == "BLOCKED"
    assert results[1].reason_code == "SYNTH_NOT_PASSED"


# --------------------------------------------------------------------------- 形式环境


def _environment() -> EDAEnvironment:
    items = {name: ProbeItem(status="OK") for name in ("yosys", "sby", "slang", "z3")}
    return EDAEnvironment(
        captured_at=datetime.now(UTC),
        isolation="none",
        image="",
        items=items,
        formal_status="OK",
        backend_status="OK",
        solver="z3",
    )


def test_formal_without_registered_environment_is_not_installed(tmp_path: Path) -> None:
    class FakeSby:
        def __init__(self) -> None:
            self.calls = 0

        def run(self, *args: object, **kwargs: object) -> object:  # pragma: no cover
            self.calls += 1
            raise AssertionError("缺环境报告时不能启动 SBY")

    store = ArtifactStore(tmp_path / "artifacts")
    sby = FakeSby()
    stages = EdaStagesV2(
        run_id=RUN_ID,
        executor=object(),  # type: ignore[arg-type]
        store=store,
        root=ROOT,
        candidates_dir=tmp_path / "candidates",
        profile=get_design_profile(DESIGN, root=ROOT),
        options=WorkflowOptionsV2(max_debug_attempts=0, formal_tasks=("fifo_bmc",)),
        simulation=object(),  # type: ignore[arg-type]
        env={},
        sby=sby,  # type: ignore[arg-type]
    )

    outcome = stages.formal(_rtl(store))

    assert outcome.status == "NOT_INSTALLED"
    assert outcome.reason_code == "FORMAL_ENVIRONMENT_MISSING"
    assert outcome.evidence is None
    assert sby.calls == 0


def test_formal_environment_loader_returns_none_when_unset(tmp_path: Path) -> None:
    assert formal_environment_from_env({}, tmp_path) is None


# --------------------------------------------------------------------------- PDK 与后端


def _pdk_payload() -> dict[str, object]:
    return {
        "pdk": "demo",
        "liberty": "lib/demo.lib",
        "tech_lef": "lef/tech.lef",
        "cell_lefs": ["lef/cells.lef"],
        "gds": ["gds/cells.gds"],
        "layer_map": "demo.map",
        "site": "unit",
        "clock_buffer": "BUF",
        "clock_buffers": ["BUF"],
        "signal_layers": "met1-met2",
        "clock_layers": "met3-met4",
        "pin_h_layer": "met5",
        "pin_v_layer": "met4",
        "signal_rc_layer": "met1",
        "clock_rc_layer": "met3",
        "power_net": "VDD",
        "ground_net": "VSS",
        "power_pin": "VPWR",
        "ground_pin": "VGND",
    }


def test_pdk_registry_is_explicit_and_never_guessed(tmp_path: Path) -> None:
    with pytest.raises(ToolNotInstalledError):
        pdk_config_from_env({}, ROOT, "demo")

    config_path = tmp_path / "pdk.json"
    config_path.write_text(json.dumps({"demo": _pdk_payload()}), encoding="utf-8")
    config = pdk_config_from_env({ENV_PDK_CONFIG: str(config_path)}, ROOT, "demo")
    assert isinstance(config, PDKConfig)
    assert config.pdk == "demo"

    with pytest.raises(ToolNotInstalledError):
        pdk_config_from_env({ENV_PDK_CONFIG: str(config_path)}, ROOT, "absent")

    mismatch = tmp_path / "mismatch.json"
    mismatch.write_text(json.dumps({"demo": {**_pdk_payload(), "pdk": "other"}}), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        pdk_config_from_env({ENV_PDK_CONFIG: str(mismatch)}, ROOT, "demo")


def test_backend_rejects_multi_clock_design(tmp_path: Path) -> None:
    class FakeOpenROAD:
        def run(self, **kwargs: object) -> object:  # pragma: no cover
            raise AssertionError("多时钟设计不应启动后端")

    store = ArtifactStore(tmp_path / "artifacts")
    liberty = store.put_text(
        run_id="synth-1",
        name="cells_lib",
        text="library(demo) {}\n",
        kind=ArtifactKind.BACKEND,
        media_type="text/plain",
        filename="cells.lib",
    )
    synthesis = SynthReport(
        status="OK", run_id="synth-1", top="async_fifo", tool="yosys",
        isolation="none", liberty=liberty,
    )
    stages = EdaStagesV2(
        run_id=RUN_ID,
        executor=object(),  # type: ignore[arg-type]
        store=store,
        root=ROOT,
        candidates_dir=tmp_path / "candidates",
        profile=get_design_profile("async_fifo", root=ROOT),
        options=WorkflowOptionsV2(
            max_debug_attempts=0, synth=True, backend=True, pdk_id="demo"
        ),
        simulation=object(),  # type: ignore[arg-type]
        env={},
        openroad=FakeOpenROAD(),  # type: ignore[arg-type]
    )

    outcome = stages.backend(synthesis)

    assert outcome.status == "BLOCKED"
    assert outcome.reason_code == "MULTI_CLOCK_UNSUPPORTED"


# --------------------------------------------------------------------------- 纯函数


def test_trusted_switch_is_strict() -> None:
    assert parse_trusted("") is False
    assert parse_trusted("true") is True
    assert parse_trusted("0") is False
    with pytest.raises(ConfigurationError):
        parse_trusted("maybe")


def test_materialize_candidate_rejects_wrong_artifact(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    wrong = store.put_text(
        run_id=RUN_ID,
        name="not_rtl",
        text="module fifo; endmodule\n",
        kind=ArtifactKind.FORMAL,
        media_type="text/plain",
        filename="fifo.sv",
    )
    with pytest.raises(ConfigurationError):
        materialize_candidate(store, tmp_path / "candidates", DESIGN, wrong)

    rtl = _rtl(store)
    path = materialize_candidate(store, tmp_path / "candidates", DESIGN, rtl)
    assert path.read_text(encoding="utf-8") == "module fifo; endmodule\n"
    assert materialize_candidate(store, tmp_path / "candidates", DESIGN, rtl) == path


def test_svg_allows_css_comments_but_rejects_active_content() -> None:
    valid = (
        b'<svg xmlns="http://www.w3.org/2000/svg">'
        b'<style>/* netlistsvg */ .wire { fill: none; }</style>'
        b'<rect class="wire"/></svg>'
    )
    validate_svg(valid)
    assert "/*" not in strip_css_comments("a/*b*/c")

    with pytest.raises(ConfigurationError):
        validate_svg(
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>/* open</style></svg>'
        )
    with pytest.raises(ConfigurationError):
        validate_svg(
            b'<svg xmlns="http://www.w3.org/2000/svg">'
            b'<style>@import url("http://x");</style></svg>'
        )


def test_sby_rejects_candidate_that_is_not_design_rtl(tmp_path: Path) -> None:
    class FakeExecutor:
        sandboxed = False
        sandbox_image = ""

        def for_workspace(self, path: Path) -> FakeExecutor:
            return self

        def run(self, *args: object, **kwargs: object) -> object:  # pragma: no cover
            raise AssertionError("候选校验失败时不能启动 SBY")

    store = ArtifactStore(tmp_path / "artifacts")
    ref = store.put_text(
        run_id=RUN_ID,
        name="wrong_kind",
        text="module fifo; endmodule\n",
        kind=ArtifactKind.FORMAL,
        media_type="text/plain",
        filename="fifo.sv",
    )
    runner = SbyRunner(FakeExecutor(), store)  # type: ignore[arg-type]

    with pytest.raises(ConfigurationError):
        runner.run("fifo_bmc", run_id=RUN_ID, environment=_environment(), rtl=ref)
