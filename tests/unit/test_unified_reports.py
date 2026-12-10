"""统一报告投影：数字只来自真实夹具字节，登记结构走合同校验。

夹具复用仓库里真实产出的 ``results.xml`` 与 Verilator ``dump.vcd``；形式/综合
按工具解析器认得的真实报告格式书写，并断言「服务端重算 == 清单登记」，
而不是把登记值抄回断言（红线 1、8、9）。
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI

from app.api.v3.unified_reports import register_unified_report_routes
from app.errors import ArtifactIntegrityError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import ToolchainProfile
from app.models.enums import ArtifactKind, Verdict
from app.models.results import SimulationCounts
from app.scheduling.models import JobOutcome
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.storage.unified_artifacts import AttemptNamespace, StagedArtifact
from app.tools.eda.job_advanced import ARTIFACTS as ADVANCED_ARTIFACTS
from app.tools.eda.job_simulation import WAVEFORM_FILENAME, WAVEFORM_NAME
from app.tools.eda.results_xml import parse_results_xml
from app.tools.eda.results_xml import testcase_details as case_rows
from app.tools.eda.vcd_index import index_waveform
from app.tools.eda.yosys import verify_synthesis_outputs
from app.workflow.unified.evidence import (
    AdvancedEvidence,
    LintEvidence,
    PublishedOutput,
    SimulationEvidence,
    StagePublication,
)
from app.workflow.unified.manifest import ManifestDocument, ManifestStageDoc
from app.workflow.unified.models import LaunchSpec, LogicalRun, RunState, StageKind, StageState
from app.workflow.unified.profiles import DEFAULT_RESOURCES
from app.workflow.unified.reports import UnifiedReportService, manifest_facts
from app.workflow.unified.runs import ReportEntry, ReportPage, ReportQuery
from tests.support.ide_api import BASE, CURSOR_KEY, ide_client, workspace_scope

FIXTURES = Path(__file__).parents[1] / "fixtures"
RESULTS_XML = (FIXTURES / "coverage/verilator-5.050/visible/results.xml").read_bytes()
OTHER_RESULTS = (FIXTURES / "coverage/verilator-5.050/hidden/results.xml").read_bytes()
WAVEFORM_VCD = (FIXTURES / "vcd/verilator-5.050/fifo_dump.vcd").read_bytes()
NATIVE_COUNTS = parse_results_xml(FIXTURES / "coverage/verilator-5.050/visible/results.xml")

ACTOR = "user:ide"
RUN_ID = "1" * 32
DESIGN_ID = "2" * 32
REVISION_ID = "3" * 32
SNAPSHOT = "sha256:" + "4" * 64
NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
REPORTS = f"{BASE}/reports"

FORMAL_STATUS = b"PASS\n"
FORMAL_LOG = b"Engine status:\n  Status: PASSED\n"
FORMAL_INVENTORY = b"ASSERT a_reset 1\nCOVER c_full 1\n"
SYNTH_STAT = b"=== fifo ===\n   Number of cells: 2\n     \\DFF 1\n     $mux 1\n"
SYNTH_NETLIST = b'{"modules":{"fifo":{"cells":{"a":{"type":"DFF"},"b":{"type":"$mux"}}}}}'
SYNTH_VERILOG = b"module fifo; endmodule\n"
SYNTH_LOG = b"Finished RTLIL representation\n"


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _attempt(scope: ResourceScope, job_id: str) -> AttemptNamespace:
    return AttemptNamespace(scope=scope, run_id=RUN_ID, job_id=job_id, attempt_id="6" * 32, fence=2)


def _artifact(attempt: AttemptNamespace, name: str, data: bytes, kind: ArtifactKind,
              filename: str | None = None) -> StagedArtifact:
    return StagedArtifact(
        attempt=attempt, name=name, filename=filename or name, kind=kind,
        media_type="application/octet-stream", checksum=_digest(data), size_bytes=len(data),
    )


def _ref(version: int = 7) -> ArtifactRef:
    return ArtifactRef(
        run_id=RUN_ID, name="run-manifest", version=version, filename="manifest.json",
        checksum=_digest(b"manifest"), size_bytes=1024, media_type="application/json",
        kind=ArtifactKind.REPORT, created_at=NOW,
    )


def _spec() -> LaunchSpec:
    return LaunchSpec(
        runtime_profile="managed-simulation", runtime_profile_version=2,
        approved_toolchain=ToolchainProfile(), top_module="fifo",
        requested_resources=DEFAULT_RESOURCES, approved_resources=DEFAULT_RESOURCES,
    )


def _run(scope: ResourceScope, *, manifest_version: int | None = 7,
         state: RunState = RunState.PASSED) -> LogicalRun:
    return LogicalRun(
        run_id=RUN_ID, scope=scope, design_id=DESIGN_ID, design_revision_id=REVISION_ID,
        snapshot_hash=SNAPSHOT, binding_checksum="sha256:" + "7" * 64,
        workflow_id="verification", workflow_version=1, workflow_sha256="sha256:" + "8" * 64,
        spec=_spec(), actor=ACTOR, state=state, generation=manifest_version or 1,
        created_at=NOW, finished_at=NOW, manifest=None if manifest_version is None else _ref(manifest_version),
    )


class _Runs:
    """只实现报告侧用到的读口；真实的分页/过滤在 MySQL 集成测里跑。"""

    def __init__(self, run: LogicalRun | None, page: ReportPage | None = None) -> None:
        self.run = run
        self.page = page
        self.queries: list[ReportQuery] = []
        self.scopes: list[ResourceScope] = []

    def get(self, *, scope: ResourceScope, run_id: str) -> LogicalRun | None:
        self.scopes.append(scope)
        return self.run if run_id == RUN_ID else None

    def list_reports(self, *, scope: ResourceScope, request: ReportQuery) -> ReportPage:
        self.scopes.append(scope)
        self.queries.append(request)
        if self.page is None:
            raise AssertionError("测试未准备报告页")
        return self.page


class _Manifests:
    """按名字返回**已登记的字节**；换掉字节即模拟证据被替换的情形。"""

    def __init__(self, document: ManifestDocument, artifacts: dict[tuple[str, str], bytes], *,
                 second: ManifestDocument | None = None) -> None:
        self.document = document
        self.second = second
        self.artifacts = dict(artifacts)

    def read_document(self, *, scope: ResourceScope, run_id: str, version: int) -> ManifestDocument:
        # 比较用得到第二个已发布版本；它只多一份清单文档，不额外登记任何产物字节。
        if self.second is not None and version == self.second.generation:
            return self.second
        if (version != self.document.generation or run_id != self.document.run_id
                or scope != self.document.scope):
            raise ResourceNotFoundError("清单版本不存在")
        return self.document

    def read_stage_artifact(self, *, scope: ResourceScope, run_id: str, version: int, stage_id: str,
                            name: str) -> tuple[StagedArtifact, bytes]:
        if (run_id, version, scope) != (self.document.run_id, self.document.generation, self.document.scope):
            raise ResourceNotFoundError("清单版本不存在")
        if (stage_id, name) not in self.artifacts:
            raise ResourceNotFoundError("阶段产物未登记")
        entry = self.document.stage(stage_id)
        assert entry is not None and entry.publication is not None
        ref = next(item for item in entry.publication.artifacts() if item.name == name)
        return ref, self.artifacts[(stage_id, name)]


def _simulation(attempt: AttemptNamespace, *, xml: bytes = RESULTS_XML, counts: SimulationCounts | None = None,
                with_waveform: bool = True, with_coverage_output: bool = True) -> tuple[StagePublication,
                                                                                          dict[tuple[str, str], bytes]]:
    result = _artifact(attempt, "results", xml, ArtifactKind.RESULTS_XML, "results.xml")
    execution = _artifact(attempt, "tool_execution", b'{"calls":[]}', ArtifactKind.REPORT)
    receipt = _artifact(attempt, "input_receipt", b"{}", ArtifactKind.REPORT)
    trace = _artifact(attempt, "tool_trace", b'{"calls":[]}', ArtifactKind.REPORT)
    outputs = [PublishedOutput(artifact_type="cocotb-results", ref=result)]
    data: dict[tuple[str, str], bytes] = {
        ("simulation", "results"): xml,
        ("simulation", "tool_execution"): b'{"calls":[]}',
        ("simulation", "input_receipt"): b"{}",
        ("simulation", "tool_trace"): b'{"calls":[]}',
    }
    if with_coverage_output:
        blob = _artifact(attempt, "coverage", b"TN:,visual\nend_of_record\n", ArtifactKind.REPORT, "coverage.dat")
        outputs.append(PublishedOutput(artifact_type="coverage-dat", ref=blob))
        data[("simulation", "coverage")] = b"TN:,visual\nend_of_record\n"
    waveform = None
    if with_waveform:
        waveform = _artifact(attempt, WAVEFORM_NAME, WAVEFORM_VCD, ArtifactKind.WAVEFORM, WAVEFORM_FILENAME)
        data[("simulation", WAVEFORM_NAME)] = WAVEFORM_VCD
    publication = StagePublication(
        attempt=attempt, session_id="9" * 32, snapshot_hash=SNAPSHOT, stage_id="simulation",
        container_execution_id="a" * 32, outcome=JobOutcome.PASSED, inputs={}, outputs=tuple(outputs),
        simulation=SimulationEvidence(
            expected_tests=(counts or NATIVE_COUNTS).tests, counts=counts or NATIVE_COUNTS,
            result=result, tool_execution=execution, input_receipt=receipt, tool_trace=trace, waveform=waveform,
        ),
    )
    return publication, data


def _lint(attempt: AttemptNamespace) -> tuple[StagePublication, dict[tuple[str, str], bytes]]:
    result = _artifact(attempt, "lint_log", b"Warning:- 2\n", ArtifactKind.LOG)
    execution = _artifact(attempt, "tool_execution", b"{}", ArtifactKind.REPORT)
    receipt = _artifact(attempt, "input_receipt", b"{}", ArtifactKind.REPORT)
    trace = _artifact(attempt, "tool_trace", b"{}", ArtifactKind.REPORT)
    data = {
        ("lint", "lint_log"): b"Warning:- 2\n", ("lint", "tool_execution"): b"{}",
        ("lint", "input_receipt"): b"{}", ("lint", "tool_trace"): b"{}",
    }
    return StagePublication(
        attempt=attempt, session_id="9" * 32, snapshot_hash=SNAPSHOT, stage_id="lint",
        container_execution_id="b" * 32, outcome=JobOutcome.PASSED, inputs={}, outputs=(),
        lint=LintEvidence(exit_code=0, errors=0, warnings=2, result=result, tool_execution=execution,
                          input_receipt=receipt, tool_trace=trace),
    ), data


def _advanced(attempt: AttemptNamespace, kind: StageKind, payload: dict[str, bytes],
              metrics: dict[str, int | dict[str, int]], *, outcome: JobOutcome,
              container: str) -> tuple[StagePublication, dict[tuple[str, str], bytes]]:
    spec = ADVANCED_ARTIFACTS[kind.value]
    assert {name for name, _, _, _ in spec} == set(payload)
    refs = {
        name: _artifact(attempt, name, raw, artifact_kind, filename)
        for name, filename, artifact_kind, _ in spec for raw in (payload[name],)
    }
    execution = _artifact(attempt, "tool_execution", b"{}", ArtifactKind.REPORT)
    receipt = _artifact(attempt, "input_receipt", b"{}", ArtifactKind.REPORT)
    trace = _artifact(attempt, "tool_trace", b"{}", ArtifactKind.REPORT)
    result = refs[spec[0][0]]
    attachments = tuple(refs[name] for name, _, _, _ in spec[1:])
    outputs: tuple[PublishedOutput, ...] = ()
    if outcome is JobOutcome.PASSED:
        port, artifact_type = {
            StageKind.FORMAL: ("formal_status", "sby-status"),
            StageKind.SYNTHESIS: ("netlist_json", "yosys-netlist"),
        }[kind]
        outputs = (PublishedOutput(artifact_type=artifact_type, ref=refs[port]),)
    data = {(kind.value, name): raw for name, raw in payload.items()}
    data.update({(kind.value, "tool_execution"): b"{}", (kind.value, "input_receipt"): b"{}",
                 (kind.value, "tool_trace"): b"{}", })
    return StagePublication(
        attempt=attempt, session_id="9" * 32, snapshot_hash=SNAPSHOT, stage_id=kind.value,
        container_execution_id=container, outcome=outcome, inputs={}, outputs=outputs,
        advanced=AdvancedEvidence(
            kind=kind, verdict=Verdict.PASS if outcome is JobOutcome.PASSED else Verdict.FAIL,
            result=result, attachments=attachments, tool_execution=execution, input_receipt=receipt,
            tool_trace=trace, metrics=metrics,
        ),
    ), data


def _formal(attempt: AttemptNamespace, *, outcome: JobOutcome = JobOutcome.PASSED) -> tuple[
        StagePublication, dict[tuple[str, str], bytes]]:
    return _advanced(
        attempt, StageKind.FORMAL,
        {"formal_status": FORMAL_STATUS, "formal_engine": FORMAL_LOG, "formal_inventory": FORMAL_INVENTORY},
        {"assertions": 1, "covers": 1}, outcome=outcome, container="c" * 32,
    )


def _synthesis(attempt: AttemptNamespace, *, cells: int = 2) -> tuple[
        StagePublication, dict[tuple[str, str], bytes]]:
    return _advanced(
        attempt, StageKind.SYNTHESIS,
        {"synthesis_stat": SYNTH_STAT, "netlist_json": SYNTH_NETLIST, "netlist_verilog": SYNTH_VERILOG,
         "synthesis_log": SYNTH_LOG},
        {"cells": cells, "cell_types": {"DFF": 1, "$mux": 1}}, outcome=JobOutcome.PASSED, container="d" * 32,
    )


def _document(scope: ResourceScope, entries: tuple[ManifestStageDoc, ...], *,
              generation: int = 7) -> ManifestDocument:
    return ManifestDocument(
        ref=_ref(generation), scope=scope, run_id=RUN_ID, generation=generation, state=RunState.PASSED,
        design_id=DESIGN_ID, design_revision_id=REVISION_ID, snapshot_hash=SNAPSHOT,
        binding_checksum="sha256:" + "7" * 64, workflow_sha256="sha256:" + "8" * 64, spec=_spec(), stages=entries,
    )


def _full_bundle(scope: ResourceScope, *, formal_outcome: JobOutcome = JobOutcome.PASSED,
                 synthesis_cells: int = 2, xml: bytes = RESULTS_XML, counts: SimulationCounts | None = None,
                 with_waveform: bool = True) -> tuple[ManifestDocument, dict[tuple[str, str], bytes]]:
    sim, sim_data = _simulation(_attempt(scope, "5" * 32), xml=xml, counts=counts, with_waveform=with_waveform)
    lint, lint_data = _lint(_attempt(scope, "b" * 32))
    formal, formal_data = _formal(_attempt(scope, "e" * 32), outcome=formal_outcome)
    synth, synth_data = _synthesis(_attempt(scope, "f" * 32), cells=synthesis_cells)
    entries = tuple(
        ManifestStageDoc(publication.stage_id,
                         StageState.PASSED if publication.outcome is JobOutcome.PASSED else StageState.FAILED,
                         None, publication)
        for publication in (lint, sim, formal, synth)
    )
    return _document(scope, entries), {**sim_data, **lint_data, **formal_data, **synth_data}


def _service(scope: ResourceScope, **kwargs: object) -> UnifiedReportService:
    document, artifacts = _full_bundle(scope, **kwargs)
    runs = _run(scope)
    return UnifiedReportService(runs=_Runs(runs, ReportPage(
        items=(ReportEntry(runs, NOW),), total=1,
    )), manifests=_Manifests(document, artifacts))


def test_native_fixture_rows_all_pass_and_match_counts() -> None:
    rows = case_rows(RESULTS_XML)
    assert [row.status for row in rows] == ["PASSED"] * NATIVE_COUNTS.tests
    assert (NATIVE_COUNTS.tests, NATIVE_COUNTS.failures, NATIVE_COUNTS.skipped) == (7, 0, 0)


def test_testcase_projection_recomputes_from_registered_bytes() -> None:
    scope = workspace_scope(ACTOR)
    view = _service(scope).testcases(scope=scope, run_id=RUN_ID)
    payload = view.payload
    assert view.availability == "AVAILABLE" and payload is not None
    assert payload.consistent is True and payload.counts == NATIVE_COUNTS
    assert len(payload.rows) == NATIVE_COUNTS.tests
    assert {row.suite for row in payload.rows} == {"fifo_test"}
    assert payload.source.stage_id == "simulation" and payload.source.checksum == _digest(RESULTS_XML)
    assert payload.source.size_bytes == len(RESULTS_XML)


def test_testcase_projection_refuses_swapped_bytes() -> None:
    scope = workspace_scope(ACTOR)
    document, artifacts = _full_bundle(scope)
    artifacts[("simulation", "results")] = OTHER_RESULTS
    service = UnifiedReportService(runs=_Runs(_run(scope)), manifests=_Manifests(document, artifacts))
    with pytest.raises(ArtifactIntegrityError, match="计数不符"):
        service.testcases(scope=scope, run_id=RUN_ID)


def test_formal_recomputes_native_status_without_claiming_signoff() -> None:
    scope = workspace_scope(ACTOR)
    view = _service(scope).formal(scope=scope, run_id=RUN_ID)
    payload = view.payload
    assert view.availability == "AVAILABLE" and payload is not None
    assert payload.native_status == "PASS" and payload.metrics == {"assertions": 1, "covers": 1}
    assert payload.mode == "bmc" and payload.signoff is False and payload.simulation_pass is False
    assert {item.name for item in payload.evidence} == {"formal_status", "formal_engine", "tool_execution",
                                                        "input_receipt"}


def test_formal_refuses_registered_verdict_conflicting_native_log() -> None:
    scope = workspace_scope(ACTOR)
    document, artifacts = _full_bundle(scope, formal_outcome=JobOutcome.FAILED)
    service = UnifiedReportService(runs=_Runs(_run(scope)), manifests=_Manifests(document, artifacts))
    with pytest.raises(ArtifactIntegrityError, match="SBY"):
        service.formal(scope=scope, run_id=RUN_ID)


def test_synthesis_cells_come_from_stat_cross_checked_with_netlist() -> None:
    scope = workspace_scope(ACTOR)
    view = _service(scope).synthesis(scope=scope, run_id=RUN_ID)
    payload = view.payload
    native = verify_synthesis_outputs(SYNTH_STAT.decode(), SYNTH_NETLIST, top="fifo")
    assert payload is not None and payload.cells == native["cells"] == 2
    assert payload.cell_types == native["cell_types"]
    assert payload.top_module == "fifo" and payload.signoff is False and payload.simulation_pass is False


def test_synthesis_refuses_registered_metric_drift() -> None:
    scope = workspace_scope(ACTOR)
    document, artifacts = _full_bundle(scope, synthesis_cells=3)
    service = UnifiedReportService(runs=_Runs(_run(scope)), manifests=_Manifests(document, artifacts))
    with pytest.raises(ArtifactIntegrityError, match="cell 指标"):
        service.synthesis(scope=scope, run_id=RUN_ID)


def test_coverage_and_mutation_report_availability_without_numbers() -> None:
    scope = workspace_scope(ACTOR)
    service = _service(scope)
    coverage = service.coverage(scope=scope, run_id=RUN_ID)
    mutation = service.mutation(scope=scope, run_id=RUN_ID)
    assert coverage.availability == "NOT_SUPPORTED" and coverage.payload is None
    assert "P8" in (coverage.reason or "")
    assert mutation.availability == "NOT_PUBLISHED" and mutation.payload is None
    assert mutation.reason and "不会由仿真或形式结论推断" in mutation.reason


def test_waveform_index_and_window_use_real_verilator_bytes() -> None:
    scope = workspace_scope(ACTOR)
    service = _service(scope)
    index = service.waveform_index(scope=scope, run_id=RUN_ID).payload
    native = index_waveform(WAVEFORM_VCD)
    assert index is not None and index.change_count == native.change_count > 0
    assert index.time_unit_fs == native.header.time_unit_fs == 1000
    assert index.signals_truncated is False
    assert index.first_time == native.first_time and index.last_time == native.last_time
    picked = [signal for signal in native.header.signals if signal.path in ("fifo.clk", "fifo.rst")]
    assert len(picked) == 2
    window = service.waveform_window(scope=scope, run_id=RUN_ID, start_time=native.first_time or 0,
                                     end_time=native.last_time or 0,
                                     signals=tuple(signal.path for signal in picked), max_points=50).payload
    symbols = {signal.symbol for signal in picked}
    assert window is not None and len(window.points) <= 50
    assert window.total_points >= len(window.points)
    assert {point.symbol for point in window.points} <= symbols
    assert all(window.start_time <= point.time <= window.end_time for point in window.points)
    assert {item.symbol for item in window.starts} == symbols
    assert window.source.checksum == _digest(WAVEFORM_VCD)


def test_waveform_window_rejects_bad_bounds_and_unknown_paths() -> None:
    scope = workspace_scope(ACTOR)
    service = _service(scope)
    with pytest.raises(InvalidRequestError, match="时间区间"):
        service.waveform_window(scope=scope, run_id=RUN_ID, start_time=20, end_time=10)
    with pytest.raises(InvalidRequestError, match="未在清单波形里声明"):
        service.waveform_window(scope=scope, run_id=RUN_ID, start_time=0, end_time=100,
                                signals=("no.such.signal",))


def test_detail_exposes_stages_availability_and_published_head() -> None:
    scope = workspace_scope(ACTOR)
    detail = _service(scope).detail(scope=scope, run_id=RUN_ID)
    assert detail.head.version == 7 and detail.head.published_state == "PASSED"
    assert detail.head.current_state == "PASSED" and detail.head.size_bytes == 1024
    assert [stage.stage_id for stage in detail.stages] == ["lint", "simulation", "formal", "synthesis"]
    simulation = next(stage for stage in detail.stages if stage.stage_id == "simulation")
    assert simulation.metrics["tests"] == NATIVE_COUNTS.tests
    assert simulation.summary == f"{NATIVE_COUNTS.tests} tests, 0 failures"
    assert simulation.artifacts and all(ref.checksum.startswith("sha256:") for ref in simulation.artifacts)
    availability = {item.kind: item.availability for item in detail.subresources}
    assert availability == {
        "testcases": "AVAILABLE", "formal": "AVAILABLE", "synthesis": "AVAILABLE",
        "coverage": "NOT_SUPPORTED", "mutation": "NOT_PUBLISHED", "waveform_index": "AVAILABLE",
    }


def test_detail_without_waveform_marks_it_not_published() -> None:
    scope = workspace_scope(ACTOR)
    document, artifacts = _full_bundle(scope, with_waveform=False)
    service = UnifiedReportService(runs=_Runs(_run(scope)), manifests=_Manifests(document, artifacts))
    detail = service.detail(scope=scope, run_id=RUN_ID)
    entry = next(item for item in detail.subresources if item.kind == "waveform_index")
    assert entry.availability == "NOT_PUBLISHED" and entry.payload is None
    assert service.waveform_index(scope=scope, run_id=RUN_ID).availability == "NOT_PUBLISHED"


def test_detail_requires_a_published_manifest() -> None:
    scope = workspace_scope(ACTOR)
    document, artifacts = _full_bundle(scope)
    manifests = _Manifests(document, artifacts)
    missing_ref = UnifiedReportService(runs=_Runs(_run(scope, manifest_version=None)), manifests=manifests)
    with pytest.raises(ResourceNotFoundError, match="权威清单"):
        missing_ref.detail(scope=scope, run_id=RUN_ID)
    unknown_run = UnifiedReportService(runs=_Runs(None), manifests=manifests)
    with pytest.raises(ResourceNotFoundError, match="逻辑 Run"):
        unknown_run.detail(scope=scope, run_id=RUN_ID)
    with pytest.raises(ResourceNotFoundError):
        missing_ref.detail(scope=scope, run_id=RUN_ID, version=99)


def test_comparison_lists_facts_and_marks_missing_as_missing() -> None:
    scope = workspace_scope(ACTOR)
    document, artifacts = _full_bundle(scope)
    facts = manifest_facts(document)
    assert facts["stage.simulation.tests"] == str(NATIVE_COUNTS.tests)
    assert facts["stage.synthesis.cells"] == "2"
    assert facts["runtime"] == "managed-simulation@2"

    class _TwoDocs:
        def __init__(self, both: tuple[ManifestDocument, ManifestDocument]) -> None:
            self._both = {doc.generation: doc for doc in both}

        def read_document(self, *, scope: ResourceScope, run_id: str, version: int) -> ManifestDocument:
            return self._both[version]

        def read_stage_artifact(self, **_: object) -> tuple[StagedArtifact, bytes]:
            raise AssertionError("比较不读产物字节")

    without_formal = _document(scope, tuple(entry for entry in document.stages if entry.stage_id != "formal"),
                               generation=8)
    service = UnifiedReportService(runs=_Runs(_run(scope)), manifests=_TwoDocs((document, without_formal)))
    comparison = service.compare(scope=scope, run_id=RUN_ID, version=None, with_run_id=RUN_ID, with_version=8)
    assert comparison.comparability_certified is False and comparison.regression_verdict is None
    assert [source.version for source in comparison.sources] == [7, 8]
    rows = {row.field: row for row in comparison.rows}
    assert rows["stage.simulation.tests"].relation == "SAME"
    assert rows["stage.formal.verdict"].relation == "MISSING"
    assert rows["stage.formal.verdict"].right is None
    # 同一份清单自比没有信息量：head 解析后一律拒绝，不返回「全 SAME」的假对比。
    for left, right in ((7, 7), (None, None), (None, 7), (7, None)):
        with pytest.raises(InvalidRequestError, match="两个不同"):
            service.compare(scope=scope, run_id=RUN_ID, version=left, with_run_id=RUN_ID, with_version=right)


@contextmanager
def _client(*, with_second: bool = False) -> Iterator[tuple]:
    scope = workspace_scope(ACTOR)
    document, artifacts = _full_bundle(scope)
    # 第二版清单只多一个已发布版本：阶段与产物指针完全一致，用来验证比较链路本身。
    second = _document(scope, document.stages, generation=8) if with_second else None
    run = _run(scope)
    page = ReportPage(
        items=(ReportEntry(run, NOW), ReportEntry(run.model_copy(update={"run_id": "7" * 32,
                                                                         "state": RunState.FAILED}), None)),
        total=3, next_created_at=NOW, next_run_id=RUN_ID,
    )
    runs = _Runs(run, page)
    service = UnifiedReportService(runs=runs, manifests=_Manifests(document, artifacts, second=second))
    app = FastAPI()
    register_unified_report_routes(app, service=service, cursor_key=CURSOR_KEY)
    with ide_client(app) as (client, directory):
        yield client, directory, runs


def test_reports_listing_pages_with_signed_cursor() -> None:
    with _client() as (client, _, runs):
        first = client.get(REPORTS, params={"limit": 2, "order": "newest", "states": ["PASSED", "FAILED"]})
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["total"] == 3 and body["count"] == 3 and body["has_more"] is True
        assert body["filters"] == {"states": ["PASSED", "FAILED"], "design_id": None, "workflow_id": None,
                                   "query": None, "order": "newest", "limit": 2}
        assert body["items"][0]["run_id"] == RUN_ID
        assert body["items"][0]["manifest_version"] == 7
        assert body["items"][1]["state"] == "FAILED"
        cursor = body["next_cursor"]
        assert runs.queries[0].states == ("PASSED", "FAILED") and runs.queries[0].after_run_id is None
        second = client.get(REPORTS, params={"limit": 2, "cursor": cursor,
                                             "states": ["PASSED", "FAILED"]})
        assert second.status_code == 200, second.text
        assert runs.queries[1].after_run_id == RUN_ID and runs.queries[1].after_created_at is not None
        # 每一页都在鉴权后的工作区作用域里查库；视图本身不在 AUDITED_ACTIONS，不制造审计噪声。
        assert runs.scopes == [workspace_scope(ACTOR)] * 2


def test_reports_cursor_is_bound_to_filters_and_rejects_tampering() -> None:
    with _client() as (client, _, runs):
        cursor = client.get(REPORTS, params={"q": "fifo"}).json()["next_cursor"]
        runs.queries.clear()
        # 与既有 IDE 列表一致：坏游标走 InvalidRequestError（422 + INVALID_REQUEST），不是 500。
        for params in ({"q": "other", "cursor": cursor}, {"cursor": cursor + "AAA"},
                       {"cursor": "plain-text"}, {"cursor": cursor, "order": "oldest"}):
            response = client.get(REPORTS, params=params)
            assert response.status_code == 422, (params, response.text)
            assert response.json()["code"] == "INVALID_REQUEST", response.text
        assert not runs.queries, "游标不匹配时不得落到存储层"


def test_reports_listing_rejects_out_of_contract_parameters() -> None:
    with _client() as (client, _, _):
        assert client.get(REPORTS, params={"limit": 101}).status_code == 422
        assert client.get(REPORTS, params={"limit": 0}).status_code == 422
        assert client.get(REPORTS, params={"order": "random"}).status_code == 422
        assert client.get(REPORTS, params={"states": ["NOT_A_STATE"]}).status_code == 422
        assert client.get(REPORTS, params={"design_id": "zz"}).status_code == 422


def test_reports_listing_without_signing_key_fails_closed() -> None:
    scope = workspace_scope(ACTOR)
    service = UnifiedReportService(runs=_Runs(_run(scope), ReportPage(items=(), total=0)),
                                   manifests=_Manifests(_document(scope, ()), {}))
    app = FastAPI()
    register_unified_report_routes(app, service=service, cursor_key=None)
    with ide_client(app) as (client, _):
        response = client.get(REPORTS)
        assert response.status_code == 500
        assert response.json()["code"] == "CONFIGURATION_ERROR"


def test_report_endpoints_serve_projection_and_download_scope_audit() -> None:
    with _client() as (client, directory, _):
        detail = client.get(f"{REPORTS}/{RUN_ID}")
        assert detail.status_code == 200, detail.text
        assert [item["kind"] for item in detail.json()["subresources"]][:2] == ["testcases", "formal"]
        testcases = client.get(f"{REPORTS}/{RUN_ID}/testcases")
        assert testcases.status_code == 200, testcases.text
        assert testcases.json()["payload"]["counts"]["tests"] == NATIVE_COUNTS.tests
        assert testcases.json()["availability"] == "AVAILABLE"
        coverage = client.get(f"{REPORTS}/{RUN_ID}/coverage")
        assert coverage.status_code == 200 and coverage.json() == {
            "kind": "coverage", "availability": "NOT_SUPPORTED", "reason": coverage.json()["reason"],
            "payload": None,
        }
        window = client.get(f"{REPORTS}/{RUN_ID}/waveform/window",
                            params={"start_time": 0, "end_time": 1000, "max_points": 10})
        assert window.status_code == 200, window.text
        assert len(window.json()["payload"]["points"]) <= 10
        assert client.get(f"{REPORTS}/{'0' * 32}").status_code == 404
        assert client.get(f"{REPORTS}/{RUN_ID}/formal", params={"stage_id": "nope"}).json()["availability"] == \
            "NOT_PUBLISHED"
        actions = [event.action for event in directory.events]
        assert actions.count(Action.DOWNLOAD_ARTIFACT) >= 5


def test_report_comparison_requires_two_versions_and_reports_facts() -> None:
    with _client(with_second=True) as (client, _, _):
        # 自比拒绝：隐式 head 与显式 head 指向同一份清单，都不给半成品对比。
        for params in ({"with_run_id": RUN_ID}, {"with_run_id": RUN_ID, "with_version": 7},
                       {"with_run_id": RUN_ID, "version": 7, "with_version": 7}):
            response = client.get(f"{REPORTS}/{RUN_ID}/comparison", params=params)
            assert response.status_code == 422, (params, response.text)
            assert response.json()["code"] == "INVALID_REQUEST", response.text
        # 未登记的版本、不可见的任一侧 Run 一律 404。
        assert client.get(f"{REPORTS}/{RUN_ID}/comparison",
                          params={"with_run_id": RUN_ID, "with_version": 9}).status_code == 404
        assert client.get(f"{REPORTS}/{RUN_ID}/comparison",
                          params={"with_run_id": "1" * 31 + "2"}).status_code == 404
        assert client.get(f"{REPORTS}/{'0' * 32}/comparison",
                          params={"with_run_id": RUN_ID}).status_code == 404
        body = client.get(f"{REPORTS}/{RUN_ID}/comparison",
                          params={"with_run_id": RUN_ID, "with_version": 8}).json()
        assert body["kind"] == "server_manifest_comparison"
        assert body["comparability_certified"] is False and body["regression_verdict"] is None
        assert [source["version"] for source in body["sources"]] == [7, 8]
        assert all(row["relation"] == "SAME" for row in body["rows"])
