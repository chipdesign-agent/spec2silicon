"""统一回归证据与单轴比较门禁；真实容器证据另由隔离演练验证。"""

from __future__ import annotations

import pytest

from app.errors import SimulationResultError
from app.models.enums import Verdict
from app.models.results import SimulationCounts
from app.persistence.unified_regression import RegressionCase, RegressionSuite, ResultPin
from app.regression.unified_evidence import RegressionSample, StageSample
from app.regression.unified_service import Axis, decide_comparison
from app.tools.eda.results_xml import testcase_verdicts as read_case_verdicts
from app.workflow.unified.models import RunState, StageState
from app.workflow.unified.runs import _idempotency_digest


def digest(char: str) -> str:
    return f"sha256:{char * 64}"


def _sample(*, passing: bool = True) -> RegressionSample:
    verdict = Verdict.PASS if passing else Verdict.FAIL
    return RegressionSample(
        run_id="a" * 32, manifest_version=3, manifest_sha256=digest("3"),
        state=RunState.PASSED if passing else RunState.FAILED, design_id="d" * 32, revision_id="e" * 32,
        snapshot_hash=digest("a"), binding_checksum=digest("b"), rtl_digest=digest("c"), inputs_digest=digest("d"),
        parameters_digest=digest("e"), workflow_digest=digest("f"), runtime_profile="managed-simulation",
        runtime_profile_version=1, approved_resources_digest=digest("0"), verification_digest=digest("1"),
        runtime_digest=digest("2"), stages=(StageSample(
            stage_id="simulation", state=StageState.PASSED if passing else StageState.FAILED,
            image_id=digest("4"), result_sha256=digest("5"), execution_sha256=digest("6"),
            trace_sha256=digest("7"), receipt_sha256=digest("8"), tool_versions={"make.version": digest("9")},
            expected_tests=1, counts=SimulationCounts(tests=1, failures=int(not passing), skipped=0),
            tests=(("fifo_test", "keeps_order", verdict),),
        ),),
    )


def test_revision_axis_compares_only_conclusive_simulation_test_transitions() -> None:
    baseline = _sample(passing=False)
    candidate = _sample().model_copy(update={"run_id": "b" * 32, "snapshot_hash": digest("1"),
                                             "rtl_digest": digest("2"), "revision_id": "f" * 32})
    comparison = decide_comparison(baseline, candidate, axis=Axis.REVISION)
    assert comparison.comparable and comparison.simulation == "improved"
    assert comparison.baseline == ResultPin.of(baseline)
    assert comparison.candidate == ResultPin.of(candidate)
    assert comparison.tests[0].before is Verdict.FAIL and comparison.tests[0].after is Verdict.PASS
    assert decide_comparison(candidate, baseline, axis=Axis.REVISION).simulation == "regressed"
    assert RegressionSample.model_validate_json(baseline.model_dump_json()) == baseline


@pytest.mark.parametrize(("axis", "field", "value", "reason"), [
    (Axis.REVISION, "verification_digest", None, "VERIFICATION_PACKAGE_UNVERIFIED"),
    (Axis.REVISION, "verification_digest", digest("a"), "VERIFICATION_PACKAGE_MISMATCH"),
    (Axis.REVISION, "runtime_digest", None, "RUNTIME_UNVERIFIED"),
    (Axis.REVISION, "runtime_digest", digest("a"), "RUNTIME_MISMATCH"),
    (Axis.REVISION, "parameters_digest", digest("a"), "PARAMETERS_MISMATCH"),
    (Axis.TOOLCHAIN, "snapshot_hash", digest("b"), "SNAPSHOT_MISMATCH"),
    (Axis.RUNTIME, "snapshot_hash", digest("b"), "SNAPSHOT_MISMATCH"),
    (Axis.RUNTIME, "inputs_digest", digest("b"), "CONSTRAINTS_OR_FIXED_INPUTS_MISMATCH"),
    (Axis.PARAMETERS, "rtl_digest", digest("b"), "RTL_MISMATCH"),
    (Axis.TOOLCHAIN, "state", RunState.TIMEOUT, "NATIVE_SIMULATION_INCONCLUSIVE"),
])
def test_missing_or_mixed_dimensions_never_emit_regression_outcome(axis, field, value, reason) -> None:
    old = _sample()
    decision = decide_comparison(old, old.model_copy(update={field: value}), axis=axis)
    assert not decision.comparable and reason in decision.reasons
    assert decision.simulation is None and not decision.tests


def test_testcase_inventory_from_validated_xml_rejects_duplicate_names_and_bad_counters() -> None:
    data = (b'<testsuite tests="2" failures="1"><testcase classname="suite" name="b"><error/></testcase>'
            b'<testcase classname="suite" name="a"/></testsuite>')
    assert read_case_verdicts(data) == (("suite", "a", Verdict.PASS), ("suite", "b", Verdict.FAIL))
    for bad in (data.replace(b'name="a"', b'name="b"'), data.replace(b'tests="2"', b'tests="0"'),
                data.replace(b'classname="suite"', b''), b'<!DOCTYPE example>' + data):
        with pytest.raises(SimulationResultError):
            read_case_verdicts(bad)


def test_suite_digest_is_independent_of_case_order_and_run_idempotency_namespaces_are_disjoint() -> None:
    case = RegressionCase(case_id="a", design_id="a" * 32, revision_id="b" * 32,
                          profile="managed-simulation", profile_version=1)
    other = case.model_copy(update={"case_id": "b"})
    a = RegressionSuite(suite_id="fifo", version=1, cases=(case, other))
    b = RegressionSuite(suite_id="fifo", version=1, cases=(other, case))
    assert a.checksum == b.checksum
    assert a.checksum != b.model_copy(update={"version": 2}).checksum
    assert _idempotency_digest("batch:case", regression=True) != _idempotency_digest("batch:case", regression=False)
