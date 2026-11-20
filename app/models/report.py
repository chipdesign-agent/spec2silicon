"""一次工作流运行的最终报告。

报告只做“汇总与引用”：所有结论字段都必须能追溯到 State 里的结构化结果
（``LintSummary`` / ``SimulationSummary``），不允许在这里重新推导或改写判定。
"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import RunStatus, Verdict
from app.models.results import LintSummary, SimulationSummary


class RunReport(BaseModel):
    """``finalize`` 节点的产物，落盘为 JSON Artifact。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str = Field(min_length=1)
    design: str = Field(min_length=1)
    requirement: str = Field(min_length=1)
    status: RunStatus
    spec_digest: str
    spec_ref: ArtifactRef
    rtl_relpath: str = ""
    rtl: list[ArtifactRef] = Field(default_factory=list)
    testbench: list[ArtifactRef] = Field(default_factory=list)
    reference_model: ArtifactRef | None = None
    lint: LintSummary | None = None
    simulation: SimulationSummary | None = None
    debug_rounds: int = Field(default=0, ge=0, description="debug 决策轮数")
    debug_retries: int = Field(default=0, ge=0, description="真正发生的 retry 次数")
    debug_notes: list[str] = Field(default_factory=list)
    artifacts: list[ArtifactRef] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _status_matches_evidence(self) -> RunReport:
        """红线 1：PASSED 必须同时满足 lint 无错且 ``results.xml`` 计数为 PASS。"""
        if self.status is RunStatus.PASSED:
            if self.simulation is None:
                raise ValueError("status=PASSED 但没有 SimulationSummary 证据")
            if self.simulation.verdict is not Verdict.PASS:
                raise ValueError(
                    f"status=PASSED 与 simulation.verdict={self.simulation.verdict.value} 矛盾"
                )
            if self.lint is not None and not self.lint.clean:
                raise ValueError("status=PASSED 但 lint 未通过")
        return self

    @property
    def counts(self) -> str:
        if self.simulation is None:
            return "-"
        c = self.simulation.counts
        return f"tests={c.tests} failures={c.failures} skipped={c.skipped}"