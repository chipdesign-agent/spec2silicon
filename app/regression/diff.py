"""Regression Diff 的纯计算（阶段十三 P1-B）。

输入只有两侧 run 证据（binding / 归档报告 / 依赖清单），刻意**不接收**
revision manifest 或文件正文——"改完变好还是变坏"与"我改了什么"是两个功能。

可比性条件与逐指标判定见 ``docs/design-provenance-and-revision-diff.md`` §6。
整体结论只看 ``visible``/``hidden`` 的真实仿真证据；形式 PASS 不替代仿真 PASS。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.design.binding import RunDesignBinding
from app.models.regression_diff import (
    REASON_CONFIG_CHANGED,
    REASON_ENVIRONMENT_CHANGED,
    REASON_ENVIRONMENT_UNKNOWN,
    REASON_PACKAGE_CHANGED,
    REASON_PROVENANCE_MISSING,
    REASON_VERIFICATION_CHANGED,
    REASON_VERIFICATION_UNKNOWN,
    ChangeVerdict,
    RegressionDiff,
    RegressionVerdict,
    RunSide,
    StageDiff,
    StageMetric,
)
from app.models.workflow_dependencies import DependencyManifest
from app.models.workflow_report_v2 import StageResultV2, WorkflowReportV2

#: 阶段展示顺序；不在表内的阶段按名称追加在后面。
STAGE_ORDER = (
    "spec",
    "design",
    "lint",
    "visible",
    "debug",
    "hidden",
    "coverage",
    "mutation",
    "formal",
    "synth",
    "schematic",
    "backend",
)
SIMULATION_STAGES = ("visible", "hidden")
#: 未执行/工具缺失：既不是提升也不是退化。
_INCONCLUSIVE = frozenset(
    {
        "PENDING",
        "RUNNING",
        "BLOCKED",
        "NOT_INSTALLED",
        "LICENSE_UNAVAILABLE",
        "UNSUPPORTED",
        "ERROR",
        "TIMEOUT",
        "INTERRUPTED",
    }
)
_NOTE = "整体结论只由真实 results.xml 的仿真证据决定；形式/覆盖率/变异证据分列，不替代仿真。"


@dataclass(frozen=True)
class RunEvidence:
    """一次 run 的比较输入；``binding`` 缺失表示历史 run（``legacy``）。"""

    run_id: str
    attempt: int
    report: WorkflowReportV2
    binding: RunDesignBinding | None = None
    dependency: DependencyManifest | None = None


def compare_evidence(left: RunEvidence, right: RunEvidence) -> RegressionDiff:
    """比较两次 run 的结果；不可比时不给提升/退化结论。"""

    side_a, side_b = _side(left), _side(right)
    reasons = _comparability_reasons(left, right)
    comparable = not reasons
    stages = _stage_diffs(left.report, right.report)
    simulation = _aggregate(
        [item.change for item in stages if item.stage in SIMULATION_STAGES]
    )
    overall: ChangeVerdict = (
        "inconclusive" if not comparable or simulation in {"missing", "inconclusive"} else simulation
    )
    design_changed = (
        side_a.design_config_hash is not None
        and side_b.design_config_hash is not None
        and side_a.design_config_hash != side_b.design_config_hash
    )
    same_snapshot = (
        side_a.snapshot_hash is not None
        and side_a.snapshot_hash == side_b.snapshot_hash
    )
    return RegressionDiff(
        a=side_a,
        b=side_b,
        comparable=comparable,
        reasons=tuple(reasons),
        design_changed=design_changed,
        same_snapshot=same_snapshot,
        stages=tuple(stages),
        verdict=RegressionVerdict(
            comparable=comparable, simulation=simulation, overall=overall, note=_NOTE
        ),
    ).sealed()


# --------------------------------------------------------------------------- 身份


def _side(evidence: RunEvidence) -> RunSide:
    binding = evidence.binding
    dependency = evidence.dependency
    return RunSide(
        run_id=evidence.run_id,
        attempt=evidence.attempt,
        provenance_status="valid" if binding is not None else "legacy",
        design_revision_id=None if binding is None else binding.design_revision_id,
        snapshot_hash=None if binding is None else binding.snapshot_hash,
        design_config_hash=None if binding is None else binding.design_config_hash,
        config_hash=None if binding is None else binding.config_hash,
        verification_digest=None if dependency is None else dependency.verification_digest,
        verification_package=evidence.report.verification_package,
        environment_complete=(
            dependency is not None and dependency.environment.complete
        ),
        simulation_status=evidence.report.simulation_status,
    )


# --------------------------------------------------------------------------- 可比性


def _comparability_reasons(left: RunEvidence, right: RunEvidence) -> list[str]:
    reasons: list[str] = []
    if left.binding is None or right.binding is None:
        # 历史 run 没有 binding：不推断 revision，也不拿它当回归基线。
        reasons.append(REASON_PROVENANCE_MISSING)
    elif left.binding.config_hash != right.binding.config_hash:
        reasons.append(REASON_CONFIG_CHANGED)

    old_digest = None if left.dependency is None else left.dependency.verification_digest
    new_digest = None if right.dependency is None else right.dependency.verification_digest
    if old_digest is None or new_digest is None:
        reasons.append(REASON_VERIFICATION_UNKNOWN)
    elif old_digest != new_digest:
        reasons.append(REASON_VERIFICATION_CHANGED)

    # 环境另查一次：只换了工具链时 ``verification_changed`` 与 ``environment_changed``
    # 会同时出现（前者是聚合指纹，后者指出具体维度），可比性结论不变。
    old_env = None if left.dependency is None else left.dependency.environment
    new_env = None if right.dependency is None else right.dependency.environment
    if old_env is None or new_env is None or not old_env.complete or not new_env.complete:
        reasons.append(REASON_ENVIRONMENT_UNKNOWN)
    elif old_env.comparison_payload() != new_env.comparison_payload():
        reasons.append(REASON_ENVIRONMENT_CHANGED)

    if left.report.verification_package != right.report.verification_package:
        reasons.append(REASON_PACKAGE_CHANGED)
    return reasons


# --------------------------------------------------------------------------- 阶段


def _stage_diffs(
    left: WorkflowReportV2, right: WorkflowReportV2
) -> list[StageDiff]:
    old = left.final_stages()
    new = right.final_stages()
    names = sorted(set(old) | set(new), key=_stage_key)
    return [
        StageDiff(
            stage=name,
            a=None if name not in old else _metric(old[name]),
            b=None if name not in new else _metric(new[name]),
            change=_change(old.get(name), new.get(name)),
        )
        for name in names
    ]


def _stage_key(name: str) -> tuple[int, str]:
    return (STAGE_ORDER.index(name) if name in STAGE_ORDER else len(STAGE_ORDER), name)


def _metric(result: StageResultV2) -> StageMetric:
    metric = StageMetric(status=result.status, attempt=result.attempt)
    simulation = result.simulation
    if simulation is not None:
        metric = metric.model_copy(
            update={
                "tests": simulation.tests,
                "failures": simulation.failures,
                "skipped": simulation.skipped,
                "expected_tests": simulation.expected_tests,
                "exit_code": simulation.exit_code,
                "timed_out": simulation.timed_out,
            }
        )
    eda = result.eda
    if eda is None:
        return metric
    if eda.kind == "coverage":
        return metric.model_copy(
            update={
                "line_percent": None if eda.line is None else eda.line.percent,
                "toggle_percent": None if eda.toggle is None else eda.toggle.percent,
            }
        )
    if eda.kind == "mutation":
        return metric.model_copy(update={"mutation_score": eda.score})
    if eda.kind == "formal":
        update: dict[str, object] = {
            "formal_tasks_passed": sum(1 for task in eda.tasks if task.status == "PASS"),
            "formal_tasks_total": len(eda.tasks),
        }
        pairs = {(task.mode, task.depth) for task in eda.tasks}
        if len(pairs) == 1:
            mode, depth = next(iter(pairs))
            update = {**update, "formal_mode": mode, "formal_depth": depth}
        return metric.model_copy(update=update)
    return metric


def _change(old: StageResultV2 | None, new: StageResultV2 | None) -> ChangeVerdict:
    if old is None or new is None:
        # 缺阶段只标 missing：没跑过的阶段不能算退化。
        return "missing"
    if old.status in _INCONCLUSIVE or new.status in _INCONCLUSIVE:
        return "inconclusive"
    if old.status == new.status:
        return "unchanged"
    if old.status == "PASSED" and new.status == "FAILED":
        return "regressed"
    if old.status == "FAILED" and new.status == "PASSED":
        return "improved"
    return "inconclusive"


def _aggregate(changes: list[ChangeVerdict]) -> ChangeVerdict:
    if not changes or all(item == "missing" for item in changes):
        return "missing"
    if "regressed" in changes:
        return "regressed"
    if "inconclusive" in changes:
        return "inconclusive"
    if "improved" in changes:
        return "improved"
    return "unchanged"


__all__ = ["SIMULATION_STAGES", "STAGE_ORDER", "RunEvidence", "compare_evidence"]
