"""统一 Regression 提交、固定结果收集和按单轴比较。"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Literal

from app.errors import (
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ConflictError,
    ResourceNotFoundError,
)
from app.models.enums import Verdict
from app.persistence.unified_regression import (
    BaselineKey,
    RegressionBaseline,
    RegressionBatch,
    RegressionLedger,
    ResultPin,
    SuiteKey,
)
from app.regression.unified_evidence import RegressionEvidenceReader, RegressionSample
from app.security.scope import ResourceScope
from app.workflow.unified.models import Contract, RunState
from app.workflow.unified.profiles import ManagedRunSubmission
from app.workflow.unified.runs import LogicalRunStore


class Axis(StrEnum):
    REVISION = "revision"
    TOOLCHAIN = "toolchain"
    RUNTIME = "runtime"
    PARAMETERS = "parameters"


class TestTransition(Contract):
    stage_id: str
    suite: str
    test: str
    before: Verdict
    after: Verdict


class Comparison(Contract):
    policy_version: Literal[1] = 1
    axis: Axis
    baseline: ResultPin
    candidate: ResultPin
    comparable: bool
    reasons: tuple[str, ...] = ()
    simulation: Literal["regressed", "improved", "unchanged"] | None = None
    tests: tuple[TestTransition, ...] = ()


def decide_comparison(baseline: RegressionSample, candidate: RegressionSample, *, axis: Axis) -> Comparison:
    """仅对分别复验的两个样本判定。没有可比性时不输出 pass/fail 变化。"""
    old, new = baseline, candidate
    reasons = []
    if old.design_id != new.design_id:
        reasons.append("DESIGN_MISMATCH")
    if old.workflow_digest != new.workflow_digest:
        reasons.append("WORKFLOW_MISMATCH")
    if old.inputs_digest != new.inputs_digest:
        reasons.append("CONSTRAINTS_OR_FIXED_INPUTS_MISMATCH")
    if axis is not Axis.REVISION and old.rtl_digest != new.rtl_digest:
        reasons.append("RTL_MISMATCH")
    if axis is not Axis.PARAMETERS and old.parameters_digest != new.parameters_digest:
        reasons.append("PARAMETERS_MISMATCH")
    # 参数在设计快照中：只允许同 RTL、编译布局与约束的参数化快照变化。
    if axis in {Axis.TOOLCHAIN, Axis.RUNTIME} and old.snapshot_hash != new.snapshot_hash:
        reasons.append("SNAPSHOT_MISMATCH")
    if old.verification_digest is None or new.verification_digest is None:
        reasons.append("VERIFICATION_PACKAGE_UNVERIFIED")
    elif old.verification_digest != new.verification_digest:
        reasons.append("VERIFICATION_PACKAGE_MISMATCH")
    if old.runtime_digest is None or new.runtime_digest is None:
        reasons.append("RUNTIME_UNVERIFIED")
    elif axis is not Axis.RUNTIME and (
        old.runtime_digest, old.runtime_profile, old.runtime_profile_version, old.approved_resources_digest,
    ) != (new.runtime_digest, new.runtime_profile, new.runtime_profile_version, new.approved_resources_digest):
        reasons.append("RUNTIME_MISMATCH")
    old_tools = tuple((s.stage_id, s.image_id, s.tool_versions) for s in old.stages)
    new_tools = tuple((s.stage_id, s.image_id, s.tool_versions) for s in new.stages)
    if not old_tools or not new_tools or any(not image or not tools for _, image, tools in (*old_tools, *new_tools)):
        reasons.append("TOOLCHAIN_UNVERIFIED")
    elif axis is not Axis.TOOLCHAIN and old_tools != new_tools:
        reasons.append("TOOLCHAIN_MISMATCH")
    before, after = _test_inventory(old), _test_inventory(new)
    if (old.state not in {RunState.PASSED, RunState.FAILED} or new.state not in {RunState.PASSED, RunState.FAILED}
            or not before or not after or Verdict.UNKNOWN in (*before.values(), *after.values())
            or any(s.expected_tests is None or s.counts.tests != s.expected_tests or len(s.tests) != s.expected_tests
                   for s in (*old.stages, *new.stages) if s.counts is not None)):
        reasons.append("NATIVE_SIMULATION_INCONCLUSIVE")
    if before.keys() != after.keys():
        reasons.append("TEST_INVENTORY_MISMATCH")
    pins = dict(baseline=ResultPin.of(old), candidate=ResultPin.of(new))
    if reasons:
        return Comparison(axis=axis, comparable=False, reasons=tuple(reasons), **pins)
    transitions = tuple(
        TestTransition(stage_id=stage, suite=suite, test=test, before=previous, after=after[stage, suite, test])
        for (stage, suite, test), previous in sorted(before.items()) if previous != after[stage, suite, test]
    )
    # 单个测试变坏不能被另一测试同步变好抵消。
    verdict = ("regressed" if any(t.after is Verdict.FAIL for t in transitions)
               else "improved" if transitions else "unchanged")
    return Comparison(axis=axis, comparable=True, simulation=verdict, tests=transitions, **pins)


def _test_inventory(sample: RegressionSample) -> dict[tuple[str, str, str], Verdict]:
    return {(stage.stage_id, suite, test): verdict
            for stage in sample.stages for suite, test, verdict in stage.tests}


class RegressionService:
    def __init__(self, *, ledger: RegressionLedger, submissions: ManagedRunSubmission,
                 runs: LogicalRunStore, evidence: RegressionEvidenceReader) -> None:
        self._ledger = ledger
        self._submissions = submissions
        self._runs = runs
        self._evidence = evidence

    def submit_batch(self, *, scope: ResourceScope, actor: str, suite: SuiteKey,
                     idempotency_key: str, authorization: dict | None = None) -> RegressionBatch:
        batch = self._ledger.open_batch(scope=scope, actor=actor, suite=suite, idempotency_key=idempotency_key)
        plan = self._ledger.get_suite(scope=scope, suite=batch.suite)
        for case in plan.cases:
            key = f"{batch.batch_id}:{case.case_id}"
            # 若在 Run/Outbox 提交后、成员登记前进程退出，重放优先找已批准 Run；不重复审批或派发。
            run = self._runs.regression_member(scope=scope, actor=actor, key=key)
            if run is None:
                if case.case_id in batch.runs:
                    raise ArtifactIntegrityError("回归 Batch 成员失去统一提交记录")
                run = self._submissions.submit(
                    scope=scope, actor=actor, design_id=case.design_id, design_revision_id=case.revision_id,
                    profile=case.profile, version=case.profile_version, idempotency_key=key, regression=True,
                    resources=case.resources, accept_clamp=case.accept_clamp, authorization=authorization,
                ).run
            self._ledger.bind_member(scope=scope, batch_id=batch.batch_id, case_id=case.case_id, run=run)
        return self._ledger.get_batch(scope=scope, batch_id=batch.batch_id)

    def capture(self, *, scope: ResourceScope, batch_id: str, case_id: str, version: int) -> ResultPin:
        batch = self._ledger.get_batch(scope=scope, batch_id=batch_id)
        run_id = batch.runs.get(case_id)
        if run_id is None:
            raise ResourceNotFoundError("该回归用例尚无已绑定 Run")
        run = self._runs.get(scope=scope, run_id=run_id)
        suite = self._ledger.get_suite(scope=scope, suite=batch.suite)
        case = next(c for c in suite.cases if c.case_id == case_id)
        if run is None or run.actor != batch.actor or not case.matches(run):
            raise ArtifactIntegrityError("回归成员与固化计划不一致")
        sample = self._evidence.read(scope=scope, run_id=run_id, version=version)
        return self._ledger.put_result(scope=scope, batch_id=batch_id, case_id=case_id, sample=sample)

    def read_result(self, *, scope: ResourceScope, batch_id: str, case_id: str, version: int) -> RegressionSample:
        sample = self._ledger.get_result(scope=scope, batch_id=batch_id, case_id=case_id, version=version)
        if self._reread(scope, ResultPin.of(sample)) != sample:
            raise ArtifactIntegrityError("账本样本与重新验字节的结果不同")
        return sample

    def pin_baseline(self, *, scope: ResourceScope, actor: str, key: BaselineKey, batch_id: str,
                     versions: Mapping[str, int]) -> RegressionBaseline:
        for case, version in versions.items():
            self.read_result(scope=scope, batch_id=batch_id, case_id=case, version=version)
        return self._ledger.put_baseline(scope=scope, actor=actor, key=key, batch_id=batch_id, versions=versions)

    def compare(self, *, scope: ResourceScope, baseline: BaselineKey, batch_id: str, case_id: str,
                version: int, axis: Axis) -> Comparison:
        fixed = self._ledger.get_baseline(scope=scope, key=baseline)
        old = fixed.results.get(case_id)
        if old is None:
            raise ResourceNotFoundError("指定基线没有此用例")
        new = ResultPin.of(self._ledger.get_result(scope=scope, batch_id=batch_id, case_id=case_id, version=version))
        baseline_batch = self._ledger.get_batch(scope=scope, batch_id=fixed.batch_id)
        candidate_batch = self._ledger.get_batch(scope=scope, batch_id=batch_id)
        if baseline_batch.suite.suite_id != candidate_batch.suite.suite_id:
            raise ConflictError("只能比较同一回归 Suite 的稳定用例标识")
        reasons = []
        samples = []
        for label, batch, pin in (("BASELINE", baseline_batch, old), ("CANDIDATE", candidate_batch, new)):
            try:
                stored = self._ledger.get_result(scope=scope, batch_id=batch.batch_id, case_id=case_id,
                                                 version=pin.manifest_version)
                current = self._reread(scope, pin)
                if current != stored:
                    raise ArtifactIntegrityError("重新验证的回归样本与账本不同")
                samples.append(current)
            except (ArtifactIntegrityError, ArtifactNotFoundError, ResourceNotFoundError, ConflictError):
                reasons.append(f"{label}_EVIDENCE_UNVERIFIED")
        if reasons:
            return Comparison(axis=axis, baseline=old, candidate=new, comparable=False, reasons=tuple(reasons))
        return decide_comparison(samples[0], samples[1], axis=axis)

    def _reread(self, scope: ResourceScope, pin: ResultPin) -> RegressionSample:
        sample = self._evidence.read(scope=scope, run_id=pin.run_id, version=pin.manifest_version)
        if ResultPin.of(sample) != pin:
            raise ArtifactIntegrityError("固定 Manifest 或证据摘要已不一致")
        return sample
