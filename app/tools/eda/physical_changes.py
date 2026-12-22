"""Bounded, user-confirmed ORFS trials. Region observations never authorize an edit."""
from __future__ import annotations

import math
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.errors import ConflictError
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.placement import Constraint, Placement
from app.persistence.orfs_run_store import OrfsRunRecord
from app.tools.eda.orfs_exploration import RunId, Utilization

Name = Annotated[str, Field(min_length=1, max_length=160)]
Coordinate = Annotated[float, Field(ge=-1e12, le=1e12)]
Digest = Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)


class Box(Strict):
    minX: Coordinate
    minY: Coordinate
    maxX: Coordinate
    maxY: Coordinate

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.minX >= self.maxX or self.minY >= self.maxY:
            raise ValueError("Select a non-empty rectangle")
        return self


class RegionRef(Strict):
    bbox_dbu: Box
    um_per_dbu: float = Field(gt=0, le=1)
    def_checksum: Digest


class Cell(Strict):
    instance: Name
    cell: Name


class RegionContext(Strict):
    region: RegionRef
    cells: int = Field(ge=0)
    wires: int = Field(ge=0)
    nets: int = Field(ge=0)
    pins: int = Field(ge=0)
    origins_per_um2: float = Field(ge=0)
    wire_um: float = Field(ge=0)
    instances: tuple[Cell, ...] = Field(max_length=12)
    net_names: tuple[Name, ...] = Field(max_length=16)
    pin_names: tuple[Name, ...] = Field(max_length=12)
    selected: tuple[Name, ...] = Field(max_length=8)
    highlighted_net: Name | None = None
    diagnostics: tuple[Name, ...] = Field(max_length=20)
    partial: bool


class Settings(Strict):
    core_utilization: int = Field(ge=1, le=95, strict=True)
    clock_period_ns: float = Field(gt=0, le=1e6, strict=True)


class Trial(Settings):
    core_utilization: Utilization


class Baseline(Strict):
    baseline_run_id: RunId
    design_id: Name
    revision_id: Name
    rtl_path: str = Field(min_length=1, max_length=512)
    top: Name
    platform: Name
    clock_port: Name
    before: Settings
    region: RegionRef | None = None


class Change(Baseline):
    after: Settings
    placement: Placement | None = None

    def constraint(self) -> Constraint | None:
        if not self.placement:
            return None
        if not self.region or self.region.um_per_dbu < 1e-6:
            raise ValueError('Select a region with valid DEF units')
        units = round(1 / self.region.um_per_dbu)
        box = self.region.bbox_dbu
        bounds = (math.ceil(box.minX), math.ceil(box.minY), math.floor(box.maxX), math.floor(box.maxY))
        if (abs(units * self.region.um_per_dbu - 1) > 1e-9 or bounds[0] >= bounds[2]
                or bounds[1] >= bounds[3] or min(bounds) < 0 or max(bounds) > 2147483647):
            raise ValueError('Invalid placement area')
        return Constraint(placement=self.placement, bounds=bounds, units=units)

    @model_validator(mode="after")
    def one_variable(self) -> Self:
        if self.placement is None:
            Trial.model_validate(self.after.model_dump())
        util_changed = self.before.core_utilization != self.after.core_utilization
        period_changed = self.before.clock_period_ns != self.after.clock_period_ns
        if sum((util_changed, period_changed, self.constraint() is not None)) != 1:
            raise ValueError("Change exactly one ORFS parameter")
        return self


class Confirmation(Strict):
    confirmed: Literal[True]
    proposal: Change


def baseline_for(run: OrfsRunRecord, region: RegionRef | None, rtl_path: str) -> Baseline:
    report = run.report
    if (run.status != "succeeded" or not report or report.status != "OK"
            or report.run_id != run.runner_run_id or report.design != run.top_module
            or report.platform != run.platform):
        raise ConflictError("Select a completed ORFS run with a matching report")
    if region:
        ref = report.artifacts.get("6_final.def")
        if not ref or ref.run_id != report.run_id or region.def_checksum != ref.checksum:
            raise ConflictError("Selected region does not match the archived DEF")
    params = run.params
    if (params.get("rtl_path") or rtl_path) != rtl_path or not rtl_path:
        raise ConflictError("Baseline RTL path mismatch")
    try:
        return Baseline(baseline_run_id=run.run_id, design_id=run.design_id, revision_id=run.revision_id,
                        top=run.top_module, platform=run.platform, rtl_path=rtl_path, region=region,
                        clock_port=params["clock_port"], before=Settings(
                            core_utilization=params["core_utilization"], clock_period_ns=params["clock_period_ns"]))
    except (KeyError, ValueError) as exc:
        raise ConflictError("Incomplete baseline ORFS configuration") from exc


def check_placement(run: OrfsRunRecord, proposal: Change, artifacts: ArtifactStore | None) -> None:
    constraint = proposal.constraint()
    if constraint:
        if artifacts is None:
            raise ConflictError('Archived DEF unavailable')
        baseline_for(run, proposal.region, proposal.rtl_path)
        constraint.check_def(artifacts.read_bytes(run.report.artifacts['6_final.def']))


def validate_trial(run: OrfsRunRecord | None, proposal: Change, *, inputs: dict[str, object],
                   rtl_checksum: str, artifacts: ArtifactStore | None = None) -> None:
    if run is None:
        raise ConflictError("Baseline unavailable in this workspace")
    base = baseline_for(run, proposal.region, proposal.rtl_path)
    expected = base.model_dump(exclude={"baseline_run_id", "before", "region"})
    expected.update(proposal.after.model_dump())
    ref = run.params.get("rtl_ref")
    if (proposal.model_dump(exclude={"after", "placement"}) != base.model_dump() or expected != inputs
            or not isinstance(ref, dict) or ref.get("checksum") != rtl_checksum):
        raise ConflictError("Trial does not match the selected immutable baseline and proposed settings")
    check_placement(run, proposal, artifacts)
