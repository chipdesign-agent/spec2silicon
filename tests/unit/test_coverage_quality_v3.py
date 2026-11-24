"""覆盖执行/质量分离的测试定义；所有 fixture 仅测契约，不是真实 EDA 结论。"""
from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import SimulationResultError
from app.models.coverage import CoverageAssessment, CoverageMetric, CoveragePolicy, CoverageReport, CoverageThresholds
from app.models.enums import ArtifactKind
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.coverage import archive_coverage, assess_coverage
from app.tools.eda.rtl_bundle import store_registered_bundle
from app.workflow.v2.registry import get_design_profile
from app.workflow.v2.schemas import (
    CoverageEvidenceV2,
    CoverageSuiteEvidence,
    SimulationEvidenceV2,
    StageResultV2,
    WorkflowOptionsV2,
)
from app.workflow.v2.simulation import CocotbSimulation


def report(hit: int = 3, total: int = 4) -> CoverageReport:
    metric = CoverageMetric(hit=hit, total=total)
    return CoverageReport(line=metric, toggle=metric, per_file=[], tool_summary={"line": metric, "toggle": metric})


@pytest.mark.parametrize("policy", [
    {"mode": "required"}, {"mode": "required", "thresholds": {}},
    {"thresholds": {"line_min": -1}}, {"thresholds": {"toggle_min": 101}},
    {"thresholds": {"line_min": float("nan")}},
])
def test_required_policy_and_thresholds_fail_closed(policy: dict) -> None:
    with pytest.raises(ValidationError):
        CoveragePolicy.model_validate(policy)


def test_quality_defaults_have_no_invented_baseline() -> None:
    assert CoveragePolicy().mode == "report-only"
    assessment = assess_coverage((report(),), CoveragePolicy())
    assert assessment.status == "not_run" and assessment.passed is None
    assert assess_coverage((None,), CoveragePolicy()).status == "unknown"
    with pytest.raises(ValidationError):
        WorkflowOptionsV2(coverage_policy=CoveragePolicy(thresholds=CoverageThresholds(line_min=50)))


@pytest.mark.parametrize("reports", [(None,), (), (report(0, 0),), (report(), None)])
def test_missing_and_zero_reports_are_unknown(reports: tuple) -> None:
    policy = CoveragePolicy(mode="required", thresholds=CoverageThresholds(line_min=0))
    assessment = assess_coverage(reports, policy)
    assert assessment.status == "unknown" and assessment.passed is None
    assert not assessment.metric_checks


def test_every_suite_is_assessed_without_summing_denominators() -> None:
    policy = CoveragePolicy(thresholds=CoverageThresholds(line_min=75, toggle_min=75))
    assessment = assess_coverage((report(4), report(2)), policy)
    assert assessment.status == "evaluated" and assessment.passed is False
    assert [item.passed for item in assessment.metric_checks] == [True, False]
    assert CoverageAssessment.model_validate_json(assessment.model_dump_json()) == assessment


@pytest.mark.parametrize("complete,total,hit", [(False, 4, 4), (True, 0, 0), (True, 4, None)])
def test_functional_required_needs_complete_positive_denominator(complete: bool, total: int, hit: int | None) -> None:
    policy = CoveragePolicy(mode="required", functional_required=True)
    assessment = assess_coverage((report(),), policy, functional_complete=complete,
                                 functional_total=total, functional_hit=hit)
    assert assessment.status == "unknown" and assessment.functional_pass is None


def test_functional_partial_bins_are_not_full_coverage() -> None:
    policy = CoveragePolicy(mode="required", functional_required=True)
    partial = assess_coverage((report(),), policy, functional_complete=True, functional_total=8, functional_hit=7)
    assert partial.status == "evaluated" and partial.functional_pass is False and partial.passed is False
    full = assess_coverage((report(),), policy, functional_complete=True, functional_total=8, functional_hit=8)
    assert full.passed is True


def evidence_at(tmp_path: Path, *, mode: str = "report-only", failed_extra: bool = False) -> CoverageEvidenceV2:
    store = ArtifactStore(tmp_path / "artifacts")
    rows = []
    reports = (report(2), report(4))
    for index, parsed in enumerate(reports):
        name = f"fixture_{index}"
        xml = store.put_text(run_id="coverage-fixture", name=f"{name}_xml", text="<testsuite/>",
                             kind=ArtifactKind.RESULTS_XML, filename="results.xml")
        execution = store.put_json(run_id="coverage-fixture", name=f"{name}_execution", payload={"fixture": True},
                                   kind=ArtifactKind.REPORT, filename="execution.json")
        parsed_ref = store.put_json(
            run_id="coverage-fixture", name=f"{name}_report", payload=parsed.model_dump(mode="json"),
            kind=ArtifactKind.REPORT, filename="coverage_report.json")
        failure = int(failed_extra and index == 1)
        sim = SimulationEvidenceV2(results_xml=xml, execution=execution, suite=name, tests=2, failures=failure,
                                   skipped=0, expected_tests=2, exit_code=failure, timed_out=False)
        rows.append(CoverageSuiteEvidence(suite=name, expected_tests=2, status="FAILED" if failure else "PASSED",
                                          simulation=sim, measurement_status="evaluated", line=parsed.line,
                                          toggle=parsed.toggle, report=parsed_ref))
    first = rows[0].simulation
    policy = CoveragePolicy(mode=mode, thresholds=CoverageThresholds(line_min=75))
    return CoverageEvidenceV2(schema_version=3, results_xml=first.results_xml, execution=first.execution,
                              line=rows[0].line, toggle=rows[0].toggle, tests=2, failures=0, skipped=0,
                              expected_tests=2, exit_code=0, timed_out=False, execution_passed=not failed_extra,
                              suites=tuple(rows), policy=policy, quality=assess_coverage(reports, policy))


def test_old_passed_meaning_is_not_reinterpreted(tmp_path: Path) -> None:
    evidence = evidence_at(tmp_path)
    assert evidence.passed is True and evidence.execution_passed is True
    assert evidence.quality.passed is False and evidence.gate_passed is True
    required = evidence_at(tmp_path / "required", mode="required")
    assert required.passed is True and required.gate_passed is False
    with pytest.raises(ValidationError):
        StageResultV2(stage="coverage", status="PASSED", rtl_checksum="sha256:" + "a" * 64,
                      eda=required, artifacts=(required.execution,))
    assert CoverageEvidenceV2.model_validate_json(evidence.model_dump_json()) == evidence


def test_additional_failure_remains_in_full_denominator(tmp_path: Path) -> None:
    evidence = evidence_at(tmp_path, failed_extra=True)
    assert evidence.passed is True
    assert evidence.execution_passed is False and evidence.gate_passed is False
    assert len(evidence.suites) == 2 and evidence.suites[1].simulation.failures == 1
    with pytest.raises(ValidationError):
        CoverageEvidenceV2.model_validate({**evidence.model_dump(), "execution_passed": True})


def test_legacy_reading_preserves_unknown_quality(tmp_path: Path) -> None:
    fixture = evidence_at(tmp_path)
    legacy = CoverageEvidenceV2(results_xml=fixture.results_xml, execution=fixture.execution,
                                line=fixture.line, toggle=fixture.toggle, tests=2, failures=0, skipped=0,
                                expected_tests=2, exit_code=0, timed_out=False)
    assert legacy.passed and legacy.quality is None and legacy.execution_passed is None
    assert CoverageEvidenceV2.model_validate_json(legacy.model_dump_json()) == legacy


def test_raw_artifacts_retained_before_failed_conversion_parse(tmp_path: Path) -> None:
    directory = tmp_path / "conversion"
    directory.mkdir()
    (directory / "coverage.dat").write_bytes(b"fixture-raw")
    (directory / "export-line.json").write_text('{"exit_code":1}', encoding="utf-8")
    store = ArtifactStore(tmp_path / "artifacts")
    refs = archive_coverage(store, run_id="coverage-fixture", directory=directory, name_prefix="fixture")
    assert {ref.filename for ref in refs} == {"coverage.dat", "export-line.json"}
    assert store.read_bytes(next(ref for ref in refs if ref.filename == "coverage.dat")) == b"fixture-raw"
    assert assess_coverage((None,), CoveragePolicy()).status == "unknown"


def test_invalid_primary_does_not_skip_registered_second_suite(tmp_path: Path) -> None:
    root = repository_root()
    profile = get_design_profile("fifo", root=root, verification_package="enhanced-v1")
    store = ArtifactStore(tmp_path / "artifacts")
    bundle = store_registered_bundle(store, "coverage-fixture", root=root, top=profile.top,
                                      entry=profile.golden_rtl, sources=profile.golden_sources,
                                      parameters=profile.parameter_values)
    calls = []

    class InvalidRunner:
        def run(self, **kwargs):
            calls.append(kwargs["testbench"])
            raise SimulationResultError("契约 fixture：没有可信 XML")

    simulation = CocotbSimulation(InvalidRunner(), store, root=root, example_dir=root / "examples/fifo",
                                  profile=profile, options=WorkflowOptionsV2(coverage=True))
    # 候选 RTL 必须落在仓库内（relative_rtl 的边界），用登记的 golden RTL 占位。
    outcome = simulation.coverage(run_id="coverage-fixture", rtl_path=root / profile.golden_rtl, bundle=bundle,
                                  verification_digest="sha256:" + "a" * 64)
    assert len(calls) == len(outcome.evidence.suites) == 2
    assert not outcome.passed and outcome.evidence.execution_passed is False
    assert all(suite.simulation is None for suite in outcome.evidence.suites)
    assert outcome.evidence.quality.status == "unknown"
