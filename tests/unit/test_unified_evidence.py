"""阶段发布与依赖选择的合成合同测试；不代表实际 EDA 结论。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from pydantic import ValidationError

from app.errors import ArtifactIntegrityError, ConfigurationError, ConflictError, FormalReportError
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.results import SimulationCounts
from app.scheduling.models import JobOutcome
from app.scheduling.unified_publication import (
    EDA_PROFILE, SIMULATION_PROFILE, StagePublicationStore, require_lint_stage, simulation_design,
)
from app.security.scope import ResourceScope
from app.storage.unified_artifacts import AttemptNamespace, StagedArtifact
from app.tools.eda.job_simulation import FrozenFifoInputs
from app.tools.eda.sby import verify_assertion_inventory, verify_assertion_locations, verify_native_status
from app.tools.eda.schematic import measure_netlist, validate_svg
from app.tools.eda.tool_trace import ObservedToolCall, ToolTrace, read_tool_trace
from app.tools.eda.yosys import verify_synthesis_outputs
from app.workflow.unified.evidence import (
    LintEvidence,
    PublishedOutput,
    SimulationEvidence,
    StagePublication,
    read_current_publications,
    select_inputs,
)
from app.workflow.unified.models import MANAGED_IMAGE_ID_KEY, Port, StageEdge, StageKind, StageSpec, Workflow


@pytest.mark.parametrize(("kind", "version", "attempt", "reason", "matching"), [
    (StageKind.NETLIST, 2, 2, "NOT_INSTALLED", True),
    (StageKind.NETLIST, 2, 1, "NOT_INSTALLED", False),
    (StageKind.NETLIST, 2, 2, "execution_timeout", False),
    (StageKind.NETLIST, 1, 2, "NOT_INSTALLED", False),
    (StageKind.SYNTHESIS, 2, 2, "NOT_INSTALLED", False),
])
def test_advanced_image_successor_applies_only_to_missing_renderer_retry(kind, version, attempt, reason, matching):
    original, successor = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    db = MagicMock()
    db.fetch_one.return_value = {"reason": reason}
    store = StagePublicationStore(db, attempts=Mock(), stages=Mock(), objects=Mock(),
                                  netlist_retry_images=(original, successor))
    spec = SimpleNamespace(runtime_profile="managed-eda", runtime_profile_version=version,
                           approved_toolchain=SimpleNamespace(declared_versions={MANAGED_IMAGE_ID_KEY: original}))
    run = SimpleNamespace(spec=spec)
    claim = SimpleNamespace(job=SimpleNamespace(job_id="c" * 32), attempt=SimpleNamespace(attempt=attempt))
    stage = StageSpec(stage_id=kind.value, kind=kind)
    assert store.netlist_retry_image(run, stage, claim) == (successor if matching else None)
    spec.approved_toolchain.declared_versions[MANAGED_IMAGE_ID_KEY] = "sha256:" + "e" * 64
    assert store.netlist_retry_image(run, stage, claim) is None


def _graph(required: bool) -> Workflow:
    output = Port(name="results", artifact_type="cocotb-results")
    consumed = Port(name="verified", artifact_type="cocotb-results")
    return Workflow(workflow_id="verification", version=1, stages=(
        StageSpec(stage_id="simulation", kind=StageKind.SIMULATION, outputs=(output,)),
        StageSpec(stage_id="consumer", kind=StageKind.SYNTHESIS, inputs=(consumed,)),
    ), edges=(StageEdge(upstream_id="simulation", downstream_id="consumer", output_name="results",
                       input_name="verified", required=required),))


def _publication(*, passed: bool = True) -> StagePublication:
    attempt = AttemptNamespace(scope=ResourceScope.workspace_scope("t", "p", "w", "user:a"),
                               run_id="1" * 32, job_id="2" * 32, attempt_id="3" * 32, fence=2)

    def ref(name: str, kind: ArtifactKind = ArtifactKind.REPORT) -> StagedArtifact:
        return StagedArtifact(attempt=attempt, name=name, filename=name, kind=kind, media_type="text/plain",
                              checksum="a" * 64, size_bytes=1)

    result = ref("results", ArtifactKind.RESULTS_XML)
    return StagePublication(
        attempt=attempt, session_id="4" * 32, snapshot_hash="sha256:" + "b" * 64,
        stage_id="simulation", container_execution_id="5" * 32,
        outcome=JobOutcome.PASSED if passed else JobOutcome.FAILED, inputs={},
        outputs=(PublishedOutput(artifact_type="cocotb-results", ref=result),) if passed else (),
        simulation=SimulationEvidence(expected_tests=7, counts=SimulationCounts(tests=7, failures=0 if passed else 7),
                                      result=result, tool_execution=ref("tool_execution"),
                                      input_receipt=ref("input_receipt")),
    )


def _row(publication: StagePublication) -> dict[str, object]:
    attempt = publication.attempt
    return dict(attempt_id=attempt.attempt_id, scope_key=attempt.scope.scope_key, run_id=attempt.run_id,
                stage_id=publication.stage_id, job_id=attempt.job_id, fencing_token=attempt.fence,
                session_id=publication.session_id, snapshot_hash=publication.snapshot_hash,
                container_execution_id=publication.container_execution_id,
                job_outcome=publication.outcome, attempt_outcome=publication.outcome,
                stage_state=publication.outcome, stage_kind=publication.kind,
                publication_json=publication.model_dump_json())


@pytest.mark.parametrize("defect", [None, "missing", "duplicate", "main", "out_of_order", "no_version"])
def test_simulation_trace_requires_actual_registered_calls(defect: str | None) -> None:
    keys = ["verilator.version", "cocotb.version", "make.version", "cxx.triplet.version", "make.bundle_sim"]
    anchor = datetime(2025, 1, 1, tzinfo=UTC)
    calls = [ObservedToolCall(
        started_at=anchor + timedelta(seconds=index), finished_at=anchor + timedelta(seconds=index + 1),
        execution=ExecutionResult(command_key=key, argv=("tool", "argument"), exit_code=0, duration_s=1.0,
                                  stdout="version 1.2.3", cwd="/private/scratch/work"),
    ) for index, key in enumerate(keys)]
    if defect == "missing":
        calls.pop(2)
    elif defect == "duplicate":
        duplicate = calls[2].execution.model_copy(update={"command_key": "cocotb.version"})
        calls[2] = calls[2].model_copy(update={"execution": duplicate})
    elif defect == "out_of_order":
        calls[0] = calls[0].model_copy(update={"finished_at": anchor + timedelta(seconds=2)})
    elif defect == "no_version":
        calls[0] = calls[0].model_copy(update={"execution": calls[0].execution.model_copy(update={"stdout": ""})})
    trace = read_tool_trace(ToolTrace(calls=tuple(calls)).model_dump_json().encode())
    main = trace.calls[-1].execution
    if defect == "main":
        main = main.model_copy(update={"exit_code": 1})
    if defect is None:
        trace.require_simulation(main)
        assert all(call.execution.cwd is None for call in trace.calls)
    else:
        with pytest.raises(ValueError, match="工具轨迹"):
            trace.require_simulation(main)


def test_frozen_recipe_survives_trace_redaction_without_exposing_workspace() -> None:
    anchor = datetime(2025, 1, 1, tzinfo=UTC)
    receipt = FrozenFifoInputs(package_digest="sha256:" + "a" * 64, recipe_digest="sha256:" + "b" * 64)
    argv = (
        "/opt/eda/env/bin/make", "-f", "/src/app/tools/eda/simulation.mk", "REPO_ROOT=/src",
        "VERIF_DIR=/src/examples/fifo/verification", "TEST_MODULE=fifo_test", "FIFO_SEED=20261112",
        "COCOTB_RANDOM_SEED=20261112", "RTL=/src/scratch/private/fifo.sv",
    )
    tool = ExecutionResult(command_key="make.bundle_sim", argv=argv, exit_code=0, duration_s=1.0,
                           cwd="/private/host", stdout="uses /src/examples/fifo/verification")
    call = ObservedToolCall(started_at=anchor, finished_at=anchor + timedelta(seconds=1), execution=tool)
    xml = (b'<testsuites><testsuite><testcase name="case"><properties>'
           b'<property name="random_seed" value="20261112" /></properties></testcase></testsuite></testsuites>')
    trace = read_tool_trace(ToolTrace(calls=(call,)).model_dump_json().encode())
    receipt.verify_execution(trace, xml)
    clean = trace.calls[0].execution
    assert clean.cwd is None and clean.argv[0] == "<path>" and clean.argv[-1] == "RTL=<path>"
    assert clean.stdout == "uses <path>"
    assert read_tool_trace(trace.model_dump_json().encode()) == trace
    wrong = tool.model_copy(update={"argv": (*argv[:2], "/src/app/tools/eda/other.mk", *argv[3:])})
    wrong_call = call.model_copy(update={"execution": wrong})
    with pytest.raises(ValueError, match="镜像内配方"):
        receipt.verify_execution(read_tool_trace(ToolTrace(calls=(wrong_call,)).model_dump_json().encode()), xml)


@pytest.mark.parametrize("stat", [
    "=== fifo ===\n   Number of cells: 2\n     \\DFF 1\n     $mux 1\n",
    "=== fifo ===\n        2 cells\n        1 DFF\n        1 $mux\n",
])
def test_synthesis_evidence_matches_types_from_both_native_reports(stat: str) -> None:
    raw = b'{"modules":{"fifo":{"cells":{"a":{"type":"DFF"},"b":{"type":"$mux"}}}}}'
    metrics = verify_synthesis_outputs(stat, raw, top="fifo")
    assert (metrics["cells"], metrics["cell_types"], metrics["area"]) == (2, {"DFF": 1, "$mux": 1}, None)
    with pytest.raises(ConfigurationError, match="分类或数量"):
        verify_synthesis_outputs(stat, raw.replace(b"$mux", b"DFF"), top="fifo")


@pytest.mark.parametrize("netlist", [
    b'{"modules":{"other":{"cells":{}}}}',
    b'{"modules":{"fifo":{"cells":{},"cells":{}}}}',
    b'{"modules":{"fifo":{}}}',
    b'{"modules":{"fifo":{"cells":{"a":{"type":1}}}}}',
])
def test_synthesis_evidence_rejects_invalid_or_ambiguous_native_netlist(netlist: bytes) -> None:
    with pytest.raises(ConfigurationError, match="无有效的原生 JSON 网表"):
        verify_synthesis_outputs("=== fifo ===\n   Number of cells: 0\n", netlist, top="fifo")


@pytest.mark.parametrize(("status", "log", "mode", "expected"), [
    ("PASS\n", "Status: PASSED\n", "bmc", "PASS"),
    ("FAIL\n", "Status: FAILED\n", "bmc", "FAIL"),
    ("PASS\n", "Status: PASSED\nTemporal induction successful.\n", "prove", "PASS"),
    ("PASS\n", "Status: PASSED\nReached cover statement in step 2 at fifo: fifo.C_EMPTY\n", "cover", "PASS"),
    ("PASS\n", "Status: FAILED\n", "bmc", None),
    ("PASS\n", "Status: PASSED\nTimed out\n", "bmc", None),
    ("PASS\n", "Status: PASSED\n", "prove", None),
    ("PASS\n", "Status: PASSED\n", "cover", None),
    ("PASS\n", "", "bmc", None),
    ("FAIL\n", "Status: PASSED\n", "bmc", None),
    ("PASS\n", "Status: PASSED\n", "other", None),
    # 以下四条是 2026-12-13 在 cda-eda:formal（SBY v0.70）内跑出的真实字节：
    # status 写的是 "<verdict> <retcode> <total_time>"，引擎日志的 Status 是小写，
    # cover 命中措辞是 "Reached cover statement in step N at <hier>: <label>"。
    ("PASS 0 3\n", "##   0:00:06  Status: passed\n", "bmc", "PASS"),
    ("PASS 0 21\n", "##   0:00:20  Status: passed\nTemporal induction successful.\n", "prove", "PASS"),
    ("PASS 0 5\n", "##   0:00:00  Reached cover statement in step 2 at fifo: fifo_properties.C_EMPTY\n"
     "##   0:00:04  Status: passed\n", "cover", "PASS"),
    ("FAIL 2 1\n", "##   0:00:01  Status: failed\n", "bmc", "FAIL"),
    # 反向：verdict 与原生退出码矛盾 / 超时或取消 / 不认识的写法，一律不当成结论。
    ("PASS 2 3\n", "##   0:00:06  Status: passed\n", "bmc", None),
    ("TIMEOUT 8 3600\n", "##   1:00:00  Status: passed\n", "bmc", None),
    ("CANCELLED 32 5\n", "##   0:00:05  Status: passed\n", "bmc", None),
    ("PASSED\n", "##   0:00:06  Status: passed\n", "bmc", None),
    ("PASS 0\n", "##   0:00:06  Status: passed\n", "bmc", None),
])
def test_native_formal_verdict_uses_status_and_engine_bytes(
    status: str, log: str, mode: str, expected: str | None,
) -> None:
    if expected is None:
        with pytest.raises(FormalReportError):
            verify_native_status(status, log, mode, expected_covers=1)
    else:
        assert verify_native_status(status, log, mode, expected_covers=1) == expected


@pytest.mark.parametrize("overlap", [False, True])
def test_formal_attributes_require_distinct_native_source_cells(overlap: bool) -> None:
    sva = "p0: assert property (ready);\np1: assert property (valid);\n"
    locations = ("fifo_sva.sv:1.1-2.30", "fifo.sv:5.1-5.30") if overlap else (
        "fifo_sva.sv:1.1-1.30", "fifo_sva.sv:2.1-2.30",
    )
    inventory = "".join(f'  attribute \\src "{location}"\n  cell $assert \\p{i}\n  end\n'
                        for i, location in enumerate(locations))
    counts = verify_assertion_inventory(sva, inventory)
    assert counts["assertions"] == 2 and counts["covers"] == 0
    if overlap:
        with pytest.raises(FormalReportError, match="唯一原生"):
            verify_assertion_locations("fifo", counts, inventory)
    else:
        verify_assertion_locations("fifo", counts, inventory)


@pytest.mark.parametrize("bad_bits", [b'"12"', b'[true]', b'[-1]', b'["?",2]'])
def test_netlist_parser_rejects_non_bit_connections(bad_bits: bytes) -> None:
    raw = (b'{"modules":{"fifo":{"cells":{},"ports":{"p":{"bits":' + bad_bits + b'}}}}}')
    with pytest.raises(ConfigurationError, match="write_json"):
        measure_netlist(raw)


def test_netlist_parser_counts_native_bits_and_preview_requires_svg() -> None:
    raw = (b'{"modules":{"fifo":{"cells":{"c0":{"connections":{"A":["x",2],"B":[3]}}},'
           b'"ports":{"p":{"bits":["0",2]}}}}}')
    assert measure_netlist(raw) == (1, 5)
    with pytest.raises(ConfigurationError):
        measure_netlist(raw.replace(b'"A":["x",2]', b'"A":["x",2],"A":[3]'))
    validate_svg(b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="2" height="2"/></svg>')
    with pytest.raises(ConfigurationError):
        validate_svg(raw)


def test_required_input_needs_current_success() -> None:
    graph = _graph(True)
    with pytest.raises(ArtifactIntegrityError):
        select_inputs(graph, "consumer", {"simulation": _publication(passed=False)})
    publication = _publication()
    assert select_inputs(graph, "consumer", {"simulation": publication}) == {
        "verified": publication.simulation.result,
    }
    with pytest.raises(ArtifactIntegrityError):
        select_inputs(graph, "consumer", {"simulation": publication}, pinned=frozenset())


def test_optional_input_is_not_replaced_after_dispatch() -> None:
    graph = _graph(False)
    publication = _publication()
    assert select_inputs(graph, "consumer", {}) == {}
    assert select_inputs(graph, "consumer", {"simulation": publication}, pinned=frozenset()) == {}
    with pytest.raises(ArtifactIntegrityError):
        select_inputs(graph, "consumer", {}, pinned=frozenset({"verified"}))


def test_publication_rejects_failed_output_and_other_attempt() -> None:
    publication = _publication()
    failed = _publication(passed=False).model_dump(mode="json")
    failed["outputs"] = [item.model_dump(mode="json") for item in publication.outputs]
    with pytest.raises(ValidationError, match="失败阶段"):
        StagePublication.model_validate(failed)
    data = publication.model_dump(mode="json")
    data["outputs"][0]["ref"]["attempt"]["fence"] = 1
    with pytest.raises(ValidationError, match="证据引用"):
        StagePublication.model_validate(data)


def test_lint_evidence_cannot_replace_simulation_or_its_port() -> None:
    original = _publication()
    data = original.model_dump(mode="json", exclude={"lint"})
    assert StagePublication.model_validate(data) == original
    lint = LintEvidence(
        exit_code=0, errors=0, warnings=2,
        result=original.native.result.model_copy(update={"kind": ArtifactKind.LOG, "name": "lint"}),
        tool_execution=original.native.tool_execution, input_receipt=original.native.input_receipt,
        tool_trace=original.native.tool_execution.model_copy(update={"name": "tool_trace"}),
    )
    with pytest.raises(ValidationError, match="仅能关联一种"):
        StagePublication.model_validate(dict(data, lint=lint))
    evidence = StagePublication.model_validate(dict(data, simulation=None, lint=lint, outputs=[]))
    assert evidence.kind is StageKind.LINT and evidence.simulation is None
    wrong_kind = _row(evidence) | {"stage_kind": StageKind.SIMULATION}
    db = Mock()
    db.fetch_all.return_value = [wrong_kind]
    run = SimpleNamespace(run_id=evidence.attempt.run_id, scope=evidence.attempt.scope,
                          snapshot_hash=evidence.snapshot_hash)
    with pytest.raises(ArtifactIntegrityError):
        read_current_publications(db, object(), run)
    stage = StageSpec(stage_id="lint", kind=StageKind.LINT,
                      outputs=(Port(name="lint", artifact_type="verilator-lint"),))
    require_lint_stage(stage, profile=EDA_PROFILE, version=1)
    with pytest.raises(ConflictError):
        simulation_design(stage, profile=EDA_PROFILE, version=1, top="fifo")
    with pytest.raises(ConflictError):
        require_lint_stage(stage, profile=SIMULATION_PROFILE, version=1)


@pytest.mark.parametrize("column", ["attempt_outcome", "stage_state", "snapshot_hash", "fencing_token"])
def test_current_publication_rejects_inconsistent_authority(column: str) -> None:
    publication = _publication()
    run = SimpleNamespace(run_id=publication.attempt.run_id, scope=publication.attempt.scope,
                          snapshot_hash=publication.snapshot_hash)
    db = Mock()
    row = _row(publication)
    db.fetch_all.return_value = [row]
    assert read_current_publications(db, object(), run) == {"simulation": publication}
    row[column] = "incorrect"
    with pytest.raises(ArtifactIntegrityError):
        read_current_publications(db, object(), run)
