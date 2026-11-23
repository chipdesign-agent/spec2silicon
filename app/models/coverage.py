"""覆盖率报告模型：百分比仅由工具报告中的计数导出，不参与修复判定。"""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import Verdict
from app.models.execution import ExecutionResult
from app.models.results import SimulationCounts


def _drop_computed(data: object, keys: frozenset[str]) -> object:
    """允许模型读回自己的 ``model_dump`` 结果。

    ``computed_field`` 会被序列化进 JSON，但输入侧又不属于字段；不回抛会
    让“落盘后再读回”的路径被 ``extra="forbid"`` 拒掉（百分比仍由计数重算）。
    只丢弃这几个已知的派生键，其余未知键仍然拒绝。
    """
    if isinstance(data, dict):
        return {key: value for key, value in data.items() if key not in keys}
    return data


class CoverageMetric(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    hit: int = Field(ge=0)
    total: int = Field(ge=0)

    @model_validator(mode="before")
    @classmethod
    def accept_computed_percent(cls, data: object) -> object:
        return _drop_computed(data, frozenset({"percent"}))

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

    @model_validator(mode="before")
    @classmethod
    def accept_computed_keys(cls, data: object) -> object:
        return _drop_computed(
            data, frozenset({"uncovered_lines", "uncovered_toggle_points"})
        )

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


class CoveragePolicy(BaseModel):
    """质量默认仅报告；required 必须显式登记至少一种质量要求。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    mode: Literal["report-only", "required"] = "report-only"
    thresholds: CoverageThresholds | None = None
    functional_required: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def explicit(self) -> Self:
        if self.mode == "required" and self.thresholds is None and not self.functional_required:
            raise ValueError("required 必须显式配置 line/toggle 下限或 functional 全命中要求")
        return self


class CoverageAssessment(BaseModel):
    """各 suite 分别评估，不把不同工具分母或失败 suite 合并抹掉。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["not_run", "unknown", "evaluated"]
    policy: CoveragePolicy
    metric_checks: tuple[CoverageQuality, ...] = ()
    functional_pass: bool | None = None
    passed: bool | None = None
    reason_code: str | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.status != "evaluated":
            if self.passed is not None or self.metric_checks or self.functional_pass is not None:
                raise ValueError("未评估的覆盖质量不能携带推测结论")
            return self
        if self.policy.thresholds is not None:
            if not self.metric_checks or any(item.thresholds != self.policy.thresholds for item in self.metric_checks):
                raise ValueError("质量评估必须使用当前显式阈值及全部 suite 结果")
        elif self.metric_checks:
            raise ValueError("未配置阈值不能声称 line/toggle 达标")
        if self.policy.functional_required != (self.functional_pass is not None):
            raise ValueError("functional 质量结论必须与显式要求一致")
        expected = all(item.passed for item in self.metric_checks) and self.functional_pass is not False
        if self.passed != expected or (not self.metric_checks and self.functional_pass is None):
            raise ValueError("质量聚合结论不一致或没有显式要求")
        return self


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
