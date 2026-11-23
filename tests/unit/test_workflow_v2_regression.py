"""v2 指纹回归与设计阶梯的单元测试定义。

全部使用真实 ``ArtifactStore`` 与真实设计注册表，但不启动任何 EDA 工具：

* ``FakeRunner`` 只按预置脚本回放观测，不执行 make / verilator / cocotb；
* 指纹比较用的是构造的三元指纹（RTL / 验证 / 候选），用于验证分组与基线裁决；
* 阶梯等级和 golden / bug 候选来自注册表真实条目（只读，不修改任何受保护资产）。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import ConfigurationError
from app.models.enums import ArtifactKind
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2.graph import WorkflowResultV2
from app.workflow.v2.regression import (
    BaselineEntryV2,
    CellObservationV2,
    CellSummaryV2,
    GroupVerdictV2,
    RegressionBaselineV2,
    RegressionCaseV2,
    RegressionPlanV2,
    RegressionReportV2,
    archive_regression_baseline,
    archive_report,
    build_baseline,
    case_from_path,
    compare_with_baseline,
    golden_case,
    load_regression_baseline,
    load_regression_report,
    new_regression_run_id,
    observation_from_workflow,
    run_regression_v2,
)
from app.workflow.v2.schemas import (
    SimulationEvidenceV2,
    StageResultV2,
    WorkflowOptionsV2,
    WorkflowReportV2,
)

ROOT = repository_root()
RUN = "v2-reg-0001"
DESIGN = "fifo"
DESIGNS = ("fifo", "async_fifo", "apb", "uart", "axi_lite")


# --------------------------------------------------------------------------- 构造工具


def _store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


def _digest(char: str) -> str:
    return "sha256:" + char * 64


def _rtl(store: ArtifactStore, name: str, design: str = DESIGN):
    return store.put_bytes(
        run_id=RUN,
        name=name,
        data=f"module {design} (); endmodule\n".encode(),
        kind=ArtifactKind.RTL,
        media_type="text/plain",
        filename=f"{design}.sv",
    )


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


def _plan(
    store: ArtifactStore,
    *,
    designs: tuple[str, ...] = (DESIGN,),
    suites: tuple[str, ...] = ("visible",),
    seeds: tuple[int, ...] = (7,),
    repetitions: int = 1,
    require_full_ladder: bool = False,
    expected: str = "PASSED",
) -> RegressionPlanV2:
    cases = tuple(
        RegressionCaseV2(
            case_id=f"{design}_golden",
            design=design,
            rtl=_rtl(store, f"regress_{design}_golden", design),
            expected=expected,
        )
        for design in designs
    )
    return RegressionPlanV2(
        cases=cases,
        suites=suites,
        seeds=seeds,
        repetitions=repetitions,
        require_full_ladder=require_full_ladder,
    )


def _obs(
    status: str = "PASSED",
    *,
    rtl: str | None = "1",
    ver: str | None = "2",
    cand: str | None = "3",
    env: bool = True,
    tests: int | None = 7,
    failures: int | None = 0,
    skipped: int | None = 0,
    reason: str | None = None,
) -> CellObservationV2:
    return CellObservationV2(
        status=status,
        reason_code=reason,
        rtl_checksum=None if rtl is None else _digest(rtl),
        verification_digest=None if ver is None else _digest(ver),
        candidate_digest=None if cand is None else _digest(cand),
        environment_complete=env,
        tests=tests,
        failures=failures,
        skipped=skipped,
    )


def _keys(plan: RegressionPlanV2) -> set[tuple[str, str, int]]:
    return {(cell.case_id, cell.suite, cell.seed) for cell in plan.cells()}


class FakeRunner:
    """按 (case, suite, seed) 回放预置观测；不执行任何工具。"""

    def __init__(self, script: dict[tuple[str, str, int], list[CellObservationV2]]) -> None:
        self._script = {key: list(value) for key, value in script.items()}
        self.calls: list[tuple[str, str, int, int]] = []

    def run(self, *, case: RegressionCaseV2, cell) -> CellObservationV2:
        key = (case.case_id, cell.suite, cell.seed)
        self.calls.append((*key, cell.repetition))
        return self._script[key][cell.repetition - 1]


def _group(
    case_id: str = "fifo_golden",
    *,
    status: str = "PASSED",
    design: str = DESIGN,
    suite: str = "visible",
    seed: int = 7,
    expected: str = "PASSED",
    rtl: str = "1",
    ver: str = "2",
    cand: str = "3",
    env: bool = True,
    reason: str | None = None,
    observations: tuple[str, ...] = ("PASSED",),
) -> GroupVerdictV2:
    summaries = tuple(
        CellSummaryV2(
            repetition=index,
            status=item,
            tests=7,
            failures=0 if item == "PASSED" else 1,
            skipped=0,
            rtl_checksum=_digest(rtl),
            verification_digest=_digest(ver),
        )
        for index, item in enumerate(observations, start=1)
    )
    return GroupVerdictV2(
        case_id=case_id,
        design=design,
        suite=suite,
        seed=seed,
        expected=expected,
        status=status,
        reason_code=reason,
        rtl_checksum=_digest(rtl),
        verification_digest=_digest(ver),
        candidate_digest=_digest(cand),
        environment_complete=env,
        observations=summaries,
    )


def _report(
    store: ArtifactStore,
    groups: tuple[GroupVerdictV2, ...],
    *,
    status: str | None = None,
) -> RegressionReportV2:
    first = groups[0]
    plan = RegressionPlanV2(
        cases=(
            RegressionCaseV2(
                case_id=first.case_id,
                design=first.design,
                rtl=_rtl(store, f"report_{first.case_id}", first.design),
                expected=first.expected,
            ),
        ),
        suites=tuple(dict.fromkeys(group.suite for group in groups)),
        seeds=tuple(dict.fromkeys(group.seed for group in groups)),
        repetitions=max(len(group.observations) for group in groups),
        require_full_ladder=False,
    )
    if status is None:
        if any(group.status == "BLOCKED" for group in groups):
            status = "BLOCKED"
        elif all(group.status == "PASSED" for group in groups):
            status = "PASSED"
        else:
            status = "FAILED"
    return RegressionReportV2(run_id=RUN, plan=plan, groups=groups, status=status)


def _evidence(store: ArtifactStore) -> SimulationEvidenceV2:
    results = store.put_text(
        run_id=RUN,
        name="reg_results",
        text=_results_xml(7, 1),
        kind=ArtifactKind.RESULTS_XML,
        media_type="application/xml",
        filename="results.xml",
    )
    execution = store.put_json(
        run_id=RUN,
        name="reg_execution",
        payload={"command": "fake", "exit_code": 1},
        kind=ArtifactKind.REPORT,
        filename="execution.json",
    )
    return SimulationEvidenceV2(
        results_xml=results,
        execution=execution,
        tests=7,
        failures=1,
        skipped=0,
        expected_tests=7,
        exit_code=1,
        timed_out=False,
    )


def _workflow_result(
    store: ArtifactStore, *, status: str, stages: tuple[StageResultV2, ...] = ()
) -> WorkflowResultV2:
    request = store.put_json(
        run_id=RUN,
        name="reg_request",
        payload={"requirement": "回归观测"},
        kind=ArtifactKind.REPORT,
        filename="request.json",
    )
    report = WorkflowReportV2(
        run_id=RUN,
        design=DESIGN,
        status=status,
        options=WorkflowOptionsV2(),
        request=request,
        stages=stages,
    )
    ref = store.put_json(
        run_id=RUN,
        name="reg_report",
        payload=report.model_dump(mode="json"),
        kind=ArtifactKind.REPORT,
        filename="report.json",
    )
    return WorkflowResultV2(run_id=RUN, status=status, report=report, report_ref=ref, state={})


# --------------------------------------------------------------------------- 分组与阶梯


def test_full_ladder_passes_without_signoff(tmp_path: Path) -> None:
    store = _store(tmp_path)
    plan = _plan(
        store, designs=DESIGNS, suites=("visible", "hidden"), seeds=(7, 11),
        repetitions=1, require_full_ladder=True,
    )
    runner = FakeRunner({key: [_obs()] for key in _keys(plan)})
    report = run_regression_v2(plan, runner, run_id=RUN, root=ROOT)

    assert len(runner.calls) == 20
    assert report.status == "PASSED"
    assert report.ladder_complete is True
    assert [row.level for row in report.ladder] == ["L0", "L1", "L2", "L3", "L4"]
    assert all(row.passed for row in report.ladder)
    assert len(report.groups) == 20
    assert report.signoff is False


def test_repetition_instability_is_flaky(tmp_path: Path) -> None:
    store = _store(tmp_path)
    plan = _plan(store, repetitions=2)
    runner = FakeRunner({("fifo_golden", "visible", 7): [_obs(), _obs("FAILED", failures=1)]})
    report = run_regression_v2(plan, runner, run_id=RUN, root=ROOT)

    group = report.groups[0]
    assert group.status == "FLAKY"
    assert group.reason_code == "STATUS_UNSTABLE"
    assert [item.repetition for item in group.observations] == [1, 2]
    assert report.status == "FAILED"


def test_fingerprint_drift_blocks_report(tmp_path: Path) -> None:
    store = _store(tmp_path)
    plan = _plan(store, repetitions=2)
    runner = FakeRunner({("fifo_golden", "visible", 7): [_obs(rtl="1"), _obs(rtl="2")]})
    report = run_regression_v2(plan, runner, run_id=RUN, root=ROOT)

    group = report.groups[0]
    assert group.status == "BLOCKED"
    assert group.reason_code == "FINGERPRINT_DRIFT"
    assert report.status == "BLOCKED"


def test_blocked_cell_propagates_reason(tmp_path: Path) -> None:
    store = _store(tmp_path)
    plan = _plan(store)
    blocked = _obs("BLOCKED", rtl=None, ver=None, cand=None, tests=None,
                   failures=None, skipped=None, reason="ENVIRONMENT_MISSING")
    runner = FakeRunner({("fifo_golden", "visible", 7): [blocked]})
    report = run_regression_v2(plan, runner, run_id=RUN, root=ROOT)

    group = report.groups[0]
    assert group.status == "BLOCKED"
    assert group.reason_code == "ENVIRONMENT_MISSING"
    assert group.rtl_checksum is None
    assert report.status == "BLOCKED"


def test_expected_failing_case_and_unexpected_pass(tmp_path: Path) -> None:
    store = _store(tmp_path)
    plan = _plan(store, expected="FAILED")

    failed_runner = FakeRunner({("fifo_golden", "visible", 7): [_obs("FAILED", failures=1)]})
    failed_report = run_regression_v2(plan, failed_runner, run_id=RUN, root=ROOT)
    assert failed_report.groups[0].status == "PASSED"
    assert failed_report.status == "PASSED"

    passed_runner = FakeRunner({("fifo_golden", "visible", 7): [_obs()]})
    passed_report = run_regression_v2(plan, passed_runner, run_id=RUN, root=ROOT)
    assert passed_report.groups[0].status == "FAILED"
    assert passed_report.groups[0].reason_code == "UNEXPECTED_PASS"
    assert passed_report.status == "FAILED"


def test_incomplete_ladder_blocks_report(tmp_path: Path) -> None:
    store = _store(tmp_path)
    plan = _plan(store, require_full_ladder=True)
    runner = FakeRunner({("fifo_golden", "visible", 7): [_obs()]})
    report = run_regression_v2(plan, runner, run_id=RUN, root=ROOT)

    assert report.ladder_complete is False
    assert [row.level for row in report.ladder] == ["L0"]
    assert report.status == "BLOCKED"


def test_plan_expands_in_fixed_order(tmp_path: Path) -> None:
    store = _store(tmp_path)
    plan = _plan(
        store, designs=(DESIGN, "apb"), suites=("visible", "hidden"),
        seeds=(3, 5), repetitions=2,
    )
    cells = plan.cells()
    assert len(cells) == 16
    assert [(cell.case_id, cell.suite, cell.seed, cell.repetition) for cell in cells][:3] == [
        ("fifo_golden", "visible", 3, 1),
        ("fifo_golden", "visible", 3, 2),
        ("fifo_golden", "visible", 5, 1),
    ]
    assert (cells[-1].case_id, cells[-1].repetition) == ("apb_golden", 2)
    assert plan.case("apb_golden").design == "apb"
    with pytest.raises(ConfigurationError):
        plan.case("fifo_bug")

    duplicated = RegressionCaseV2(
        case_id="fifo_golden", design=DESIGN,
        rtl=_rtl(store, "regress_dup_golden"),
    )
    with pytest.raises(ValidationError):
        RegressionPlanV2(
            cases=(duplicated, duplicated), suites=("visible",), seeds=(3,),
            repetitions=1, require_full_ladder=False,
        )


# --------------------------------------------------------------------------- 基线与比较


def test_baseline_categories(tmp_path: Path) -> None:
    store = _store(tmp_path)
    baseline = build_baseline(_report(store, (_group(),)))
    assert baseline.entries[0].status == "PASSED"

    same = compare_with_baseline(_report(store, (_group(),)), baseline)
    assert [diff.category for diff in same] == ["STILL_PASSING"]

    failed_report = _report(store, (_group(status="FAILED", observations=("FAILED",)),))
    assert [diff.category for diff in compare_with_baseline(failed_report, baseline)] == [
        "NEW_FAILURE"
    ]

    failing_baseline = build_baseline(failed_report)
    fixed = compare_with_baseline(_report(store, (_group(),)), failing_baseline)
    assert [diff.category for diff in fixed] == ["FIXED"]

    drifted = compare_with_baseline(_report(store, (_group(ver="4"),)), baseline)
    assert [diff.category for diff in drifted] == ["FINGERPRINT_DRIFT"]

    unknown = compare_with_baseline(_report(store, (_group(env=False),)), baseline)
    assert [diff.category for diff in unknown] == ["ENVIRONMENT_UNKNOWN"]


def test_baseline_reports_missing_and_added(tmp_path: Path) -> None:
    store = _store(tmp_path)
    baseline = build_baseline(_report(store, (_group(),)))
    diffs = compare_with_baseline(_report(store, (_group("fifo_bug"),)), baseline)
    assert sorted(diff.category for diff in diffs) == ["ADDED", "MISSING"]
    assert {diff.case_id for diff in diffs} == {"fifo_golden", "fifo_bug"}


def test_build_baseline_rejects_unstable_group(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _report(
        store, (_group(status="FLAKY", observations=("PASSED", "FAILED")),), status="FAILED",
    )
    with pytest.raises(ConfigurationError):
        build_baseline(report)


def test_regression_with_baseline_blocks_on_drift(tmp_path: Path) -> None:
    store = _store(tmp_path)
    plan = _plan(store)
    baseline = RegressionBaselineV2(entries=(
        BaselineEntryV2(
            case_id="fifo_golden", design=DESIGN, suite="visible", seed=7, status="PASSED",
            rtl_checksum=_digest("1"), verification_digest=_digest("9"),
            candidate_digest=_digest("3"), environment_complete=True,
        ),
    ))
    runner = FakeRunner({("fifo_golden", "visible", 7): [_obs()]})
    report = run_regression_v2(plan, runner, run_id=RUN, baseline=baseline, root=ROOT)

    assert report.status == "BLOCKED"
    assert [diff.category for diff in report.baseline] == ["FINGERPRINT_DRIFT"]


# --------------------------------------------------------------------------- 归档与候选


def test_archive_report_roundtrip(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _report(store, (_group(),))
    first = archive_report(store, run_id=RUN, report=report)
    second = archive_report(store, run_id=RUN, report=report)

    assert first.kind is ArtifactKind.REPORT
    assert (first.version, second.version) == (1, 2)
    assert first.checksum == second.checksum
    assert RegressionReportV2.model_validate_json(store.read_bytes(first)) == report
    assert new_regression_run_id().startswith("regress-")


def test_golden_and_bug_case_registration(tmp_path: Path) -> None:
    store = _store(tmp_path)
    case = golden_case(store, run_id=RUN, design=DESIGN, root=ROOT)
    assert case.case_id == "fifo_golden"
    assert case.expected == "PASSED"
    assert case.rtl.kind is ArtifactKind.RTL and case.rtl.size_bytes > 0

    sample = ROOT / "examples" / "fifo" / "bugs" / "bug_full_off_by_one.sv"
    bug = case_from_path(store, run_id=RUN, design=DESIGN, path=sample, root=ROOT)
    assert bug.case_id == "fifo_bug_full_off_by_one"
    assert bug.expected == "FAILED"

    for rejected in (
        ROOT / "examples" / "fifo" / "mutants" / "x.sv",
        tmp_path / "outside.sv",
        ROOT / "examples" / "fifo" / "bugs" / "bug_double.txt",
    ):
        with pytest.raises(ConfigurationError):
            case_from_path(store, run_id=RUN, design=DESIGN, path=rejected, root=ROOT)


def test_observation_from_workflow_requires_manifest(tmp_path: Path) -> None:
    store = _store(tmp_path)
    stage = StageResultV2(
        stage="visible",
        status="FAILED",
        attempt=0,
        rtl_checksum=_digest("1"),
        simulation=_evidence(store),
    )
    result = _workflow_result(store, status="BLOCKED", stages=(stage,))
    observation = observation_from_workflow(store, result, suite="visible")

    assert observation.status == "BLOCKED"
    assert observation.reason_code == "MISSING_DEPENDENCY_MANIFEST"
    assert (observation.tests, observation.failures) == (7, 1)
    assert observation.rtl_checksum is None
    assert observation.environment_complete is False


def test_observation_from_workflow_rejects_nonfinal_report(tmp_path: Path) -> None:
    store = _store(tmp_path)
    result = _workflow_result(store, status="RUNNING")
    observation = observation_from_workflow(store, result, suite="visible")

    assert observation.status == "ERROR"
    assert observation.reason_code == "REPORT_NOT_FINAL"


# --------------------------------------------------------------------------- 基线归档


def test_baseline_archive_roundtrip(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _report(store, (_group(),))
    first_baseline, first = archive_regression_baseline(store, run_id=RUN, report=report)
    second_baseline, second = archive_regression_baseline(store, run_id=RUN, report=report)

    assert first.kind is ArtifactKind.REPORT
    assert (first.version, second.version) == (1, 2)
    assert first.checksum == second.checksum
    assert load_regression_baseline(store, first) == first_baseline
    assert load_regression_baseline(store, second) == second_baseline
    assert first_baseline.entries[0].case_id == "fifo_golden"

    with pytest.raises(ConfigurationError):
        archive_regression_baseline(store, run_id="v2-reg-other", report=report)


def test_load_regression_artifacts_reject_foreign_content(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _report(store, (_group(),))
    report_ref = archive_report(store, run_id=RUN, report=report)
    assert load_regression_report(store, report_ref) == report

    # RTL 不是 REPORT，直接在类型边界拒绝
    with pytest.raises(ConfigurationError):
        load_regression_report(store, report.plan.cases[0].rtl)
    with pytest.raises(ConfigurationError):
        load_regression_baseline(store, report.plan.cases[0].rtl)

    # 类型对但结构不是回归报告/基线：不猜内容，直接拒绝
    bad = store.put_text(
        run_id=RUN,
        name="bad_regression",
        text="{}",
        kind=ArtifactKind.REPORT,
        filename="bad.json",
    )
    with pytest.raises(ConfigurationError):
        load_regression_report(store, bad)
    with pytest.raises(ConfigurationError):
        load_regression_baseline(store, bad)
