"""Immutable ORFS experiment contracts and the independent promotion rule."""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.rtl_bundle import text_bundle_digest
from app.security.scope import ResourceScope
from app.tools.eda.orfs_exploration import OrfsExploreRequest, OrfsObservation, RunId, Utilization


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class OrfsPolicy(Frozen):
    version: Literal[1] = 1
    generator: Literal["fixed-neighbors", "history-llm", "utilization-ladder"]
    objective: Literal["area", "power", "timing", "balanced"] = "balanced"
    model_identity: str | None = None

    @property
    def policy_id(self) -> str:
        return text_bundle_digest(self.model_dump(mode="json")).removeprefix("sha256:")


class ExperimentRequest(OrfsExploreRequest):
    verification_run_id: RunId


class OrfsExperiment(Frozen):
    experiment_id: RunId
    scope: ResourceScope
    actor: str
    design_id: str
    revision_id: str
    baseline_run_id: RunId
    verification_run_id: RunId
    verification_manifest_checksum: str
    cohort_digest: str
    sandbox_image: str
    sandbox_resources: dict[str, int | str]
    history: tuple[OrfsObservation, ...] = Field(min_length=1, max_length=8)
    control_policy: OrfsPolicy
    challenger_policy: OrfsPolicy
    control: tuple[Utilization, Utilization, Utilization]
    challenger: tuple[Utilization, Utilization, Utilization]
    created_at: datetime

    @model_validator(mode="after")
    def distinct_trials(self) -> OrfsExperiment:
        values = set((*self.control, *self.challenger))
        if len(values) != 6 or values.intersection(obs.core_utilization for obs in self.history):
            raise ValueError("需要六个互不重复、且未进入历史的试验参数")
        if self.control_policy.policy_id == self.challenger_policy.policy_id:
            raise ValueError("不能将同一策略与自身进行晋升试验")
        return self

    def trials(self) -> tuple[OrfsTrial, ...]:
        trials = []
        for index, (control, challenger) in enumerate(zip(self.control, self.challenger, strict=True)):
            arms = (("control", control), ("challenger", challenger))
            if index % 2:
                arms = arms[::-1]
            for arm, utilization in arms:
                trials.append(OrfsTrial(
                    run_id=uuid5(NAMESPACE_URL, f"chipdesign:orfs-experiment:{self.experiment_id}:{index}:{arm}").hex,
                    pair=index + 1, arm=arm, core_utilization=utilization,
                ))
        return tuple(trials)


class OrfsTrial(Frozen):
    run_id: RunId
    pair: int
    arm: Literal["control", "challenger"]
    core_utilization: Utilization


class PromotionDecision(Frozen):
    protocol: Literal["orfs-area-no-regression-v1"] = "orfs-area-no-regression-v1"
    outcome: Literal["promoted", "retained", "blocked", "canceled"]
    reason: str
    median_area_improvement: float | None = None
    evidence: tuple[OrfsObservation, ...] = ()


def decide_promotion(plan: OrfsExperiment, evidence: tuple[OrfsObservation, ...]) -> PromotionDecision:
    """Server-owned rule. Compare core area with independent physical gates."""
    by_id = {obs.run_id: obs for obs in evidence}
    trials = plan.trials()
    if len(evidence) != 6 or set(by_id) != {trial.run_id for trial in trials}:
        return PromotionDecision(outcome="blocked", reason="incomplete_pairs", evidence=evidence)
    if any(by_id[trial.run_id].core_utilization != trial.core_utilization for trial in trials):
        return PromotionDecision(outcome="blocked", reason="trial_input_mismatch", evidence=evidence)
    for obs in evidence:
        p = obs.ppa
        if (not obs.toolchain_pinned or obs.route_drc_violations is None or obs.elapsed_seconds is None
                or any(n is None for n in (p.setup_ws_ns, p.hold_ws_ns, p.core_area_um2, p.power_total_w))):
            return PromotionDecision(outcome="blocked", reason="incomplete_physical_evidence", evidence=evidence)
        if (obs.route_drc_violations != 0 or p.flow_error_count not in (None, 0)
                or p.setup_ws_ns < 0 or p.hold_ws_ns < 0 or p.core_area_um2 <= 0):
            return PromotionDecision(outcome="retained", reason="physical_gate_failed", evidence=evidence)
    gains = []
    for pair in range(1, 4):
        arms = {trial.arm: by_id[trial.run_id] for trial in trials if trial.pair == pair}
        control, challenger = arms["control"], arms["challenger"]
        a, b = control.ppa, challenger.ppa
        gain = (a.core_area_um2 - b.core_area_um2) / a.core_area_um2
        if (gain < 0 or b.power_total_w > a.power_total_w * 1.01
                or challenger.elapsed_seconds > control.elapsed_seconds * 1.10
                or b.setup_ws_ns < a.setup_ws_ns - 0.05 or b.hold_ws_ns < a.hold_ws_ns - 0.05):
            return PromotionDecision(outcome="retained", reason="paired_regression", evidence=evidence)
        gains.append(gain)
    improvement = median(gains)
    return PromotionDecision(
        outcome="promoted" if improvement >= 0.02 else "retained",
        reason="passes_policy" if improvement >= 0.02 else "insufficient_area_improvement",
        median_area_improvement=improvement, evidence=evidence,
    )
