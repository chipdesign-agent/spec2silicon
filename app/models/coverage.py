"""覆盖率报告模型：百分比仅由工具报告中的计数导出，不参与修复判定。"""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import Verdict
from app.models.execution import ExecutionResult
from app.models.results import SimulationCounts


class CoverageMetric(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    hit: int = Field(ge=0)
    total: int = Field(ge=0)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if self.hit > self.total:
            raise ValueError("命中数不能超过总数")
        return self

    @computed_field
    @property
    def percent(self) -> float | None:
        return 100.0 * self.hit / self.total if self.total else None


class CoverageFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source: str
    line: CoverageMetric
    toggle: CoverageMetric
    line_counts: dict[int, int]
    toggle_counts: dict[str, int]

    @computed_field
    @property
    def uncovered_lines(self) -> list[int]:
        return sorted(line for line, count in self.line_counts.items() if count == 0)

    @computed_field
    @property
    def uncovered_toggle_points(self) -> list[str]:
        return sorted(point for point, count in self.toggle_counts.items() if count == 0)


class CoverageReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    line: CoverageMetric
    toggle: CoverageMetric
    per_file: list[CoverageFile]
    tool_summary: dict[str, CoverageMetric]
    semantics: str = "Verilator line 类型的 LCOV DA；toggle 类型的 BRDA；命中次数 >= 1"


class CoverageThresholds(BaseModel):
    """无默认门槛；调用者必须显式指定至少一个百分比下限。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    line_min: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    toggle_min: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)

    @model_validator(mode="after")
    def explicit(self) -> Self:
        if self.line_min is None and self.toggle_min is None:
            raise ValueError("必须显式配置至少一个质量下限，无默认阈值")
        return self


class CoverageQuality(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    thresholds: CoverageThresholds
    line_pass: bool | None
    toggle_pass: bool | None
    passed: bool


class CoverageRun(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    run_id: str
    run_dir: str
    isolation: dict[str, object]
    execution: ExecutionResult
    counts: SimulationCounts
    simulation_verdict: Verdict
    report: CoverageReport
    artifacts: list[ArtifactRef]
    coverage_dat_bytes: int = Field(gt=0)
