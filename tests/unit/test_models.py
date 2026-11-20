"""模型层红线测试：PASS 不能靠退出码，checksum 必须合规。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.models.artifacts import ArtifactRef, normalize_checksum
from app.models.enums import ArtifactKind, ToolStatus, Verdict
from app.models.results import (
    SimulationCounts,
    SimulationSummary,
    ToolProbe,
    VersionParts,
    derive_simulation_verdict,
)
from app.models.specification import (
    CornerCase,
    DesignSpec,
    FifoParameters,
    FunctionalRequirement,
    Port,
)

VALID_CHECKSUM = "0" * 64


def _artifact(kind: ArtifactKind = ArtifactKind.RESULTS_XML, version: int = 1) -> ArtifactRef:
    return ArtifactRef(
        run_id="run-1",
        name="results",
        version=version,
        filename="results.xml",
        checksum=VALID_CHECKSUM,
        size_bytes=10,
        media_type="application/xml",
        kind=kind,
    )


def _results_xml_ref() -> ArtifactRef:
    return _artifact()


# --------------------------------------------------------------------------- ArtifactRef


def test_checksum_is_normalized_to_prefixed_lowercase():
    assert normalize_checksum("A" * 64) == "sha256:" + "a" * 64
    assert normalize_checksum("sha256:" + "b" * 64) == "sha256:" + "b" * 64


@pytest.mark.parametrize("bad", ["", "xyz", "sha256:1234", "g" * 64])
def test_invalid_checksum_is_rejected(bad: str):
    with pytest.raises(ValidationError):
        ArtifactRef(
            run_id="run-1",
            name="x",
            version=1,
            filename="x.log",
            checksum=bad,
            size_bytes=0,
            media_type="text/plain",
            kind=ArtifactKind.LOG,
        )


def test_uri_and_relative_path_are_derived_from_fields():
    ref = _artifact(version=3)
    assert ref.uri == "artifact://run-1/results/v3/results.xml"
    assert ref.relative_path == "run-1/results/v0003/results.xml"


@pytest.mark.parametrize("bad_filename", ["../x", "a/b", "..", ""])
def test_filename_traversal_is_rejected(bad_filename: str):
    with pytest.raises(ValidationError):
        ArtifactRef(
            run_id="run-1",
            name="x",
            version=1,
            filename=bad_filename,
            checksum=VALID_CHECKSUM,
            size_bytes=0,
            media_type="text/plain",
            kind=ArtifactKind.LOG,
        )


# --------------------------------------------------------------------------- 仿真结论


def test_summary_cannot_claim_pass_when_failures_exist():
    with pytest.raises(ValidationError):
        SimulationSummary(
            run_id="run-1",
            design="fifo",
            simulator="verilator",
            counts=SimulationCounts(tests=5, failures=1),
            results_xml=_results_xml_ref(),
            verdict=Verdict.PASS,
        )


def test_summary_rejects_zero_tests_as_pass():
    with pytest.raises(ValidationError):
        SimulationSummary(
            run_id="run-1",
            design="fifo",
            simulator="verilator",
            counts=SimulationCounts(tests=0, failures=0),
            results_xml=_results_xml_ref(),
            verdict=Verdict.PASS,
        )


def test_summary_from_counts_derives_verdict_from_results_only():
    passing = SimulationSummary.from_counts(
        run_id="run-1",
        design="fifo",
        simulator="verilator",
        results_xml=_results_xml_ref(),
        counts=SimulationCounts(tests=12, failures=0),
        expected_tests=12,
    )
    failing = SimulationSummary.from_counts(
        run_id="run-1",
        design="fifo",
        simulator="verilator",
        results_xml=_results_xml_ref(),
        counts=SimulationCounts(tests=12, failures=2),
        expected_tests=12,
    )
    missing_tests = SimulationSummary.from_counts(
        run_id="run-1",
        design="fifo",
        simulator="verilator",
        results_xml=_results_xml_ref(),
        counts=SimulationCounts(tests=11, failures=0),
        expected_tests=12,
    )

    assert passing.verdict is Verdict.PASS and passing.passed is True
    assert failing.verdict is Verdict.FAIL and failing.passed is False
    assert missing_tests.verdict is Verdict.FAIL


def test_results_xml_must_be_typed_as_results_xml():
    with pytest.raises(ValidationError):
        SimulationSummary.from_counts(
            run_id="run-1",
            design="fifo",
            simulator="verilator",
            results_xml=_artifact(kind=ArtifactKind.LOG),
            counts=SimulationCounts(tests=1, failures=0),
        )


def test_counts_reject_impossible_numbers():
    with pytest.raises(ValidationError):
        SimulationCounts(tests=2, failures=2, skipped=1)


def test_derive_verdict_treats_skipped_as_unknown():
    assert derive_simulation_verdict(SimulationCounts(tests=4, failures=0, skipped=1), None) is (
        Verdict.UNKNOWN
    )


# --------------------------------------------------------------------------- 工具探测


def test_tool_probe_ok_requires_version_and_executable():
    with pytest.raises(ValidationError):
        ToolProbe(tool="verilator", status=ToolStatus.OK, executable="/usr/bin/verilator")


def test_tool_probe_not_installed_must_not_carry_executable():
    with pytest.raises(ValidationError):
        ToolProbe(
            tool="verilator", status=ToolStatus.NOT_INSTALLED, executable="/usr/bin/verilator"
        )


def test_version_parts_compare_verilator_style_versions():
    assert VersionParts.parse("Verilator 5.020 2024-01-01") == VersionParts(
        major=5, minor=20, patch=0
    )
    assert VersionParts.parse("5.020") < VersionParts.parse("5.036")
    assert VersionParts.parse("5.050") >= VersionParts.parse("5.036")
    assert VersionParts.parse("no numbers here") is None


# --------------------------------------------------------------------------- Specification


def _fifo_spec(**overrides) -> DesignSpec:
    payload = {
        "design": "fifo",
        "title": "同步 FIFO",
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "ports": [
            Port(name="clk", direction="input"),
            Port(name="rst", direction="input"),
            Port(name="din", direction="input", width=8),
            Port(name="dout", direction="output", width=8),
        ],
        "functional_requirements": [
            FunctionalRequirement(id="FR-001", statement="full = (count == DEPTH)", source="golden")
        ],
        "corner_cases": [
            CornerCase(id="CC-001", condition="满时写", expected="写入被忽略，不覆盖")
        ],
    }
    payload.update(overrides)
    return DesignSpec(**payload)


def test_spec_rejects_duplicate_ports():
    with pytest.raises(ValidationError):
        _fifo_spec(
            ports=[
                Port(name="clk", direction="input"),
                Port(name="clk", direction="input"),
            ]
        )


def test_spec_rejects_duplicate_requirement_ids():
    with pytest.raises(ValidationError):
        _fifo_spec(
            functional_requirements=[
                FunctionalRequirement(id="FR-001", statement="a"),
                FunctionalRequirement(id="FR-001", statement="b"),
            ]
        )


def test_spec_digest_changes_when_requirement_text_changes():
    first = _fifo_spec()
    second = _fifo_spec(
        functional_requirements=[
            FunctionalRequirement(id="FR-001", statement="full = (count == DEPTH - 1)")
        ]
    )
    assert first.digest() != second.digest()
    assert first.digest() == _fifo_spec().digest()


def test_fifo_parameters_enforce_power_of_two_depth():
    params = FifoParameters()
    assert (params.pointer_width, params.count_width) == (4, 5)
    with pytest.raises(ValidationError):
        FifoParameters(depth=12)


def test_port_declaration_renders_width():
    assert Port(name="dout", direction="output", width=8).to_declaration() == (
        "output logic [7:0] dout"
    )
    assert Port(name="clk", direction="input").to_declaration() == "input logic clk"
