"""物理优化的不可变计划与会话契约；建议不是执行授权。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.rtl_bundle import logical_path, text_bundle_digest
from app.tools.eda.physical_changes import RegionContext
from app.tools.eda.physical_risk import RtlEdit
from app.tools.eda.placement import Placement

Id = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Digest = Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]
Objective = Literal["area", "power", "timing", "balanced"]
Status = Literal[
    "QUEUED",
    "ANALYZING",
    "WAITING_APPROVAL",
    "APPROVED",
    "EXECUTING",
    "STOP_AFTER_CURRENT",
    "COMPLETED",
    "BLOCKED",
    "CANCELED",
]
ACTIVE = frozenset({"QUEUED", "ANALYZING", "APPROVED", "EXECUTING", "STOP_AFTER_CURRENT"})


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Budget(Strict):
    rounds: int = Field(default=3, ge=1, le=3, strict=True)
    orfs_runs: int = Field(default=6, ge=1, le=6, strict=True)
    model_calls_per_round: int = Field(default=4, ge=1, le=4, strict=True)
    wall_seconds: int = Field(default=86400, ge=60, le=86400, strict=True)


class Targets(Strict):
    objective: Objective = "balanced"
    instance_area_max_um2: float | None = Field(default=None, gt=0)
    power_max_w: float | None = Field(default=None, gt=0)
    setup_min_ns: float = Field(default=0, ge=0)
    hold_min_ns: float = Field(default=0, ge=0)


class SessionRequest(Strict):
    baseline_run_id: Id
    verification_run_id: Id | None = None
    history_run_ids: tuple[Id, ...] = Field(default=(), max_length=8)
    question: str = Field(
        default="Audit historical failures and propose evidence-bound physical improvements.",
        min_length=3,
        max_length=2000,
    )
    targets: Targets = Targets()
    budget: Budget = Budget()
    include_rtl: bool = False
    region_context: RegionContext | None = None


class MessageRequest(Strict):
    text: str = Field(min_length=3, max_length=2000)
    intent: Literal["analyze", "revise"] = "analyze"
    expected_version: int = Field(ge=0, strict=True)


class Finding(Strict):
    title: str = Field(min_length=1, max_length=160)
    observation: str = Field(min_length=1, max_length=1000)
    hypothesis: str = Field(max_length=1000)
    evidence_ids: tuple[str, ...] = Field(default=(), max_length=16)
    missing_evidence: tuple[str, ...] = Field(default=(), max_length=8)


class Candidate(Strict):
    candidate_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    kind: Literal["utilization", "placement", "rtl"]
    rationale: str = Field(min_length=1, max_length=1200)
    risk: str = Field(min_length=1, max_length=800)
    validation: str = Field(min_length=1, max_length=800)
    evidence_ids: tuple[str, ...] = Field(default=(), max_length=16)
    core_utilization: int | None = Field(default=None, ge=20, le=65, strict=True)
    placement: Placement | None = None
    rtl_path: str | None = Field(default=None, max_length=240)
    rtl_edit: RtlEdit | None = None

    @model_validator(mode="after")
    def one_change(self) -> Self:
        if sum(value is not None for value in (self.core_utilization, self.placement, self.rtl_edit)) != 1:
            raise ValueError("每个候选只能包含一类修改")
        if (
            (self.kind == "utilization") != (self.core_utilization is not None)
            or (self.kind == "placement") != (self.placement is not None)
            or (self.kind == "rtl") != (self.rtl_edit is not None)
        ):
            raise ValueError("候选类型与修改不匹配")
        if self.kind == "rtl":
            if self.rtl_path is None or logical_path(self.rtl_path) != self.rtl_path:
                raise ValueError("RTL 修改必须指定安全逻辑路径")
        elif self.rtl_path is not None:
            raise ValueError("非 RTL 候选不能修改路径")
        return self


class Proposal(Strict):
    summary: str = Field(min_length=1, max_length=2000)
    findings: tuple[Finding, ...] = Field(default=(), max_length=12)
    candidates: tuple[Candidate, ...] = Field(default=(), max_length=3)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({item.candidate_id for item in self.candidates}) != len(self.candidates):
            raise ValueError("候选标识重复")
        return self


class Plan(Strict):
    version: int = Field(ge=1)
    verification_run_id: Id | None = None
    evidence_ref: ArtifactRef
    evidence_checksum: Digest
    targets: Targets
    budget: Budget
    proposal: Proposal
    created_at: datetime
    signoff: Literal[False] = False

    @property
    def checksum(self) -> str:
        return text_bundle_digest(self.model_dump(mode="json"))


class PlanEdit(Strict):
    verification_run_id: Id | None = None
    proposal: Proposal
    targets: Targets
    budget: Budget


class Approval(Strict):
    expected_version: int = Field(ge=1, strict=True)
    checksum: Digest
    candidate_ids: tuple[str, ...] = Field(min_length=1, max_length=3)
    auto_parameters: bool = False
    allow_rtl: bool = False

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len(set(self.candidate_ids)) != len(self.candidate_ids):
            raise ValueError("批准候选重复")
        return self


class Session(Strict):
    session_id: Id
    scope_key: str
    design_id: str
    actor: str
    request: SessionRequest
    status: Status = "QUEUED"
    version: int = 0
    plan_checksum: str | None = None
    evidence_ref: ArtifactRef | None = None
    model: dict
    created_at: datetime
    updated_at: datetime
    round: int = 1
    model_calls: int = 0
    total_runs: int = 0
    event_seq: int = 0
    fence: int = 0
    lease_until: datetime | None = None
    approval: Approval | None = None
    approved_by: str | None = None
    cancel_requested: bool = False
    reason: str = ""
    summary: str = ""
    signoff: Literal[False] = False


class Trial(Strict):
    trial_id: Id
    session_id: Id
    plan_version: int
    candidate: Candidate
    status: Literal["RESERVED", "VERIFYING", "RUNNING", "COMPLETED", "BLOCKED"] = "RESERVED"
    revision_id: str | None = None
    verification_run_id: str | None = None
    orfs_run_id: str | None = None
    result: dict | None = None
    reason: str = ""


class SessionEvent(Strict):
    seq: int
    kind: str
    payload: dict
    created_at: datetime
