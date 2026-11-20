"""v2 契约单测定义。这里的 Artifact 元数据是合成 fixture，不是工具运行证据。"""
from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import InvalidRequestError, SpecValidationError, StateContractError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.workflow.v2.contracts import relative_file
from app.workflow.v2.registry import (
    get_design_profile,
    load_registered_spec,
    supported_designs,
    validate_specification,
)
from app.workflow.v2.schemas import (
    SimulationEvidenceV2,
    StageResultV2,
    WorkflowOptionsV2,
    WorkflowReportV2,
    WorkflowRequestV2,
)
from app.workflow.v2.state import StageRecordV2, append_stage_records, merge_artifacts_v2

ROOT = Path(__file__).resolve().parents[2]


def ref(kind: ArtifactKind, name: str = "fixture", *, checksum: str = "a") -> ArtifactRef:
    return ArtifactRef(
        run_id="unit-fixture", name=name, version=1, filename=f"{name}.json",
        checksum="sha256:" + checksum * 64, size_bytes=1,
        media_type="application/json", kind=kind,
    )


@pytest.mark.parametrize(("design", "level", "counts", "clocks", "reset_active"), [
    ("fifo", "L0", (7, 3), ("clk",), 1),
    ("async_fifo", "L1", (1, 1), ("wclk", "rclk"), 1),
    ("apb", "L2", (1, 1), ("PCLK",), 0),
    ("uart", "L3", (1, 1), ("clk",), 1),
    ("spi", "L3", (1, 1), ("clk",), 1),
    ("axi_lite", "L4", (1, 1), ("ACLK",), 0),
])
def test_registered_designs(design, level, counts, clocks, reset_active):
    profile = get_design_profile(design, root=ROOT)
    assert profile.level == level
    assert (profile.visible.expected_tests, profile.hidden.expected_tests) == counts
    assert tuple(domain.clock for domain in profile.clocks) == clocks
    assert all(domain.reset_active == reset_active for domain in profile.clocks)
    assert profile.top == design
    assert profile.reference_model == f"app/models/reference/{design}_model.py"
    spec = load_registered_spec(profile, root=ROOT)
    assert validate_specification(profile, spec, root=ROOT) == spec
    assert profile.suite("hidden").path != profile.suite("visible").path


def test_registry_does_not_fallback_or_mutate():
    assert len(supported_designs()) == 6
    with pytest.raises(InvalidRequestError):
        get_design_profile("../../fifo", root=ROOT)
    profile = get_design_profile("fifo", root=ROOT)
    with pytest.raises(ValidationError):
        profile.visible.expected_tests = 1
    assert [(task.mode, task.depth) for task in profile.formal_tasks] == [
        ("bmc", 24), ("prove", 32), ("cover", 48),
    ]


@pytest.mark.parametrize(
    "mutation", ["parameter", "port", "reset", "clock", "requirement", "extra"]
)
def test_spec_contract_rejects_unsupported_behavior(mutation):
    profile = get_design_profile("fifo", root=ROOT)
    spec = load_registered_spec(profile, root=ROOT)
    if mutation == "parameter":
        spec.parameters["DEPTH"] = 32
    elif mutation == "port":
        spec.ports[0].direction = "output"
    elif mutation == "reset":
        spec.reset_strategy = "异步复位"
    elif mutation == "clock":
        spec.clocking = "下降沿"
    elif mutation == "requirement":
        spec.functional_requirements[0].statement = "改变固定行为"
    else:
        extra = spec.functional_requirements[0].model_copy(update={"id": "FR-999"})
        spec.functional_requirements.append(extra)
    with pytest.raises(SpecValidationError):
        validate_specification(profile, spec, root=ROOT)


def test_spec_order_is_not_interface_semantics():
    profile = get_design_profile("apb", root=ROOT)
    spec = load_registered_spec(profile, root=ROOT)
    spec.ports.reverse()
    spec.functional_requirements.reverse()
    spec.corner_cases.reverse()
    assert validate_specification(profile, spec, root=ROOT) == spec


@pytest.mark.parametrize("path", [
    "../rtl.sv", "/tmp/a.sv", "C:/a.sv", "a\\b.sv", "a//b.sv", "a/./b.sv",
    "a/b.", "a/NUL.sv", "https://example/a.sv",
])
def test_relative_asset_paths_reject_aliases(path):
    with pytest.raises(ValueError):
        relative_file(path)


def request_payload() -> dict:
    return {
        "design": "fifo", "requirement": "保持已登记的同步 FIFO 行为",
        "rtl": {"kind": "generate"},
    }


def test_request_has_no_client_supplied_test_count_path_or_trust():
    payload = request_payload()
    for unknown in ("expected_tests", "trusted", "isolation", "rtl_path", "command"):
        with pytest.raises(ValidationError):
            WorkflowRequestV2.model_validate({**payload, unknown: 1})
    request = WorkflowRequestV2.model_validate(payload)
    assert request.options.required_stages() == ("spec", "design", "lint", "visible", "hidden")
    assert request.options.trace_format == "none"
    request.validate_profile(get_design_profile("fifo", root=ROOT))
    with pytest.raises(InvalidRequestError):
        request.validate_profile(get_design_profile("uart", root=ROOT))


@pytest.mark.parametrize("options", [
    {"schematic": True}, {"backend": True, "synth": True}, {"pdk_id": "sky130"},
    {"formal_tasks": ["fifo_bmc", "fifo_bmc"]}, {"max_debug_attempts": 6},
    {"timeout_s": float("nan")}, {"trace_format": "invalid"},
])
def test_options_fail_closed(options):
    with pytest.raises(ValidationError):
        WorkflowOptionsV2.model_validate(options)


def test_request_rejects_wrong_spec_source_and_foreign_formal_task():
    with pytest.raises(ValidationError):
        WorkflowRequestV2.model_validate({**request_payload(), "spec_source": "artifact"})
    with pytest.raises(ValidationError):
        WorkflowRequestV2.model_validate({
            **request_payload(), "options": {"formal_tasks": ["uart_bmc"]},
        })


def simulation(count: int, **changes) -> SimulationEvidenceV2:
    return SimulationEvidenceV2.model_validate({
        "results_xml": ref(ArtifactKind.RESULTS_XML, "results"),
        "execution": ref(ArtifactKind.REPORT, "execution"), "tests": count,
        "expected_tests": count, "failures": 0, "skipped": 0, "exit_code": 0,
        "timed_out": False, **changes,
    })


@pytest.mark.parametrize("changes", [
    {"exit_code": 1}, {"timed_out": True}, {"tests": 6}, {"failures": 1}, {"skipped": 1},
])
def test_simulation_success_requires_all_counts_and_execution(changes):
    evidence = simulation(7, **changes)
    assert not evidence.passed
    with pytest.raises(ValidationError):
        StageResultV2(stage="visible", status="PASSED", rtl_checksum="sha256:" + "a" * 64,
                      simulation=evidence)


def report_payload() -> dict:
    rtl = ref(ArtifactKind.RTL, "rtl")
    stages = [StageResultV2(
        stage=name, status="PASSED", rtl_checksum=rtl.checksum,
        artifacts=(ref(ArtifactKind.REPORT, f"stage_{name}"),),
    ) for name in ("spec", "design", "lint")]
    stages.extend(StageResultV2(
        stage=name, status="PASSED", rtl_checksum=rtl.checksum, simulation=simulation(count),
    ) for name, count in (("visible", 7), ("hidden", 3)))
    return {
        "run_id": "unit-fixture", "design": "fifo", "status": "PASSED",
        "options": WorkflowOptionsV2(), "request": ref(ArtifactKind.REPORT, "request"),
        "specification": ref(ArtifactKind.SPEC, "spec"), "rtl": rtl,
        "dependency_manifest": ref(ArtifactKind.REPORT, "manifest"), "stages": stages,
    }


def test_report_does_not_replace_simulation_with_other_stages():
    payload = report_payload()
    report = WorkflowReportV2.model_validate(payload)
    assert report.simulation_status == "PASSED"
    assert report.signoff is False
    assert WorkflowReportV2.model_validate_json(report.model_dump_json()) == report
    with pytest.raises(ValidationError):
        WorkflowReportV2.model_validate({**payload, "stages": payload["stages"][:-1]})
    with pytest.raises(ValidationError):
        WorkflowReportV2.model_validate({**payload, "options": WorkflowOptionsV2(synth=True)})
    with pytest.raises(ValidationError):
        WorkflowReportV2.model_validate({**payload, "rtl": ref(ArtifactKind.RTL, checksum="b")})
    payload["stages"][-1] = StageResultV2(
        stage="hidden", status="PASSED", rtl_checksum=payload["rtl"].checksum,
        simulation=simulation(1),
    )
    with pytest.raises(ValidationError):
        WorkflowReportV2.model_validate(payload)


def test_report_recomputes_claimed_simulation_status():
    payload = {**report_payload(), "status": "BLOCKED", "stages": [], "simulation_status": "PASSED"}
    assert WorkflowReportV2.model_validate(payload).simulation_status == "UNKNOWN"


def test_reducers_append_versions_but_reject_conflicting_history():
    first = ref(ArtifactKind.RTL, "rtl")
    second = first.model_copy(update={"version": 2})
    assert merge_artifacts_v2([first], [first, second]) == [first, second]
    with pytest.raises(StateContractError):
        merge_artifacts_v2([first], [first.model_copy(update={"checksum": "sha256:" + "b" * 64})])
    record = StageRecordV2(stage="visible", status="FAILED", attempt=0,
                           report=ref(ArtifactKind.REPORT, "stage"))
    assert append_stage_records([record], [record]) == [record]
    with pytest.raises(StateContractError):
        append_stage_records([record], [record.model_copy(update={"status": "PASSED"})])


def test_legacy_request_defaults_remain_separate():
    from app.api.schemas import RunRequest
    from app.graph.deps import DEFAULT_EXPECTED_TESTS, DEFAULT_TESTBENCH_RELPATH

    assert RunRequest(requirement="保留旧 FIFO 默认行为").expected_tests == 7
    assert DEFAULT_EXPECTED_TESTS == 7
    assert DEFAULT_TESTBENCH_RELPATH == "verification/fifo_test.py"
