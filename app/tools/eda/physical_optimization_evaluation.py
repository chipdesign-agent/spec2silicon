"""物理优化 v2 独立评价；缺指标不补零，模型不能决定晋升。"""

from __future__ import annotations

from pydantic import Field

from app.tools.eda.orfs import OrfsPPA
from app.verification.physical_optimization_models import Strict, Targets


class Observation(Strict):
    run_id: str
    revision_id: str
    status: str
    ppa: OrfsPPA | None = None
    route_drc: int | None = None
    elapsed_seconds: float | None = Field(default=None, ge=0)
    comparison_key: str | None = None
    report_checksum: str | None = None
    reason: str = ""


def evaluate(baseline: Observation, trial: Observation, targets: Targets) -> dict:
    result = {
        "protocol": "physical-optimization-v2",
        "signoff": False,
        "baseline_run_id": baseline.run_id,
        "run_id": trial.run_id,
        "comparable": False,
        "targets_met": None,
        "improved": None,
        "outcome": "unknown",
        "reasons": [],
        "changes": {},
    }
    if trial.status != "succeeded":
        return result | {"outcome": "execution_failed", "reasons": [trial.reason or trial.status]}
    b = trial.ppa
    required = ("instance_area_um2", "power_total_w", "setup_ws_ns", "hold_ws_ns", "flow_error_count")
    if (
        b is None
        or trial.route_drc is None
        or trial.elapsed_seconds is None
        or trial.report_checksum is None
        or trial.comparison_key is None
        or any(getattr(b, key) is None for key in required)
    ):
        return result | {"reasons": ["incomplete_physical_evidence"]}
    gates = (
        trial.route_drc == 0
        and b.flow_error_count == 0
        and b.instance_area_um2 > 0
        and b.setup_ws_ns >= targets.setup_min_ns
        and b.hold_ws_ns >= targets.hold_min_ns
    )
    met = gates and (targets.instance_area_max_um2 is None or b.instance_area_um2 <= targets.instance_area_max_um2)
    met = met and (targets.power_max_w is None or b.power_total_w <= targets.power_max_w)
    result["targets_met"] = met
    if not gates:
        return result | {"outcome": "physical_gate_failed", "reasons": ["drc_timing_or_flow_gate"]}
    a = baseline.ppa
    if baseline.status != "succeeded" or a is None:
        return result | {"outcome": "feasibility_recovered", "reasons": ["no_successful_baseline"]}
    if (
        baseline.comparison_key is None
        or baseline.comparison_key != trial.comparison_key
        or baseline.report_checksum is None
    ):
        return result | {"outcome": "not_comparable", "reasons": ["frozen_conditions_differ"]}
    if baseline.elapsed_seconds is None or any(getattr(a, key) is None for key in required):
        return result | {"reasons": ["incomplete_baseline"]}
    if a.instance_area_um2 <= 0 or a.power_total_w <= 0:
        return result | {"reasons": ["invalid_baseline_denominator"]}
    area = (a.instance_area_um2 - b.instance_area_um2) / a.instance_area_um2
    power = (a.power_total_w - b.power_total_w) / a.power_total_w
    timing = min(b.setup_ws_ns, b.hold_ws_ns) - min(a.setup_ws_ns, a.hold_ws_ns)
    result.update(
        comparable=True, changes={"instance_area_gain": area, "power_gain": power, "worst_slack_gain_ns": timing}
    )
    guard = (
        b.power_total_w <= a.power_total_w * 1.01
        and b.setup_ws_ns >= a.setup_ws_ns - 0.05
        and b.hold_ws_ns >= a.hold_ws_ns - 0.05
        and trial.elapsed_seconds <= baseline.elapsed_seconds * 1.10
    )
    gains = {
        "area": area >= 0.02,
        "power": power >= 0.02,
        "timing": timing >= 0.05,
        "balanced": area >= 0 and power >= 0 and timing >= 0 and (area >= 0.02 or power >= 0.02 or timing >= 0.05),
    }
    improved = guard and gains[targets.objective]
    return result | {
        "improved": improved,
        "outcome": "improved" if improved else "retained",
        "reasons": [] if improved else ["no_regression_guard" if not guard else "insufficient_improvement"],
    }
