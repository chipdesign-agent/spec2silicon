"""Regression Diff（比较执行**结果**）的契约模型（阶段十三 P1-B）。

口径来源：``docs/design-provenance-and-revision-diff.md`` §6。

与 :mod:`app.models.design_diff` 的边界：
* 本模块只描述 run 证据（binding / 报告 / 依赖清单）的比较结果，
  **没有**任何 revision manifest、文件正文或 ``snapshot_hash`` 之外的设计字段；
* ``verdict.overall`` 只由 ``visible``/``hidden`` 两个仿真阶段决定；
  ``coverage``/``mutation``/``formal`` 只逐条呈现——形式 PASS 不替代仿真 PASS。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models.rtl_bundle import text_bundle_digest

REGRESSION_DIFF_SCHEMA_VERSION = 1

ProvenanceStatus = Literal["valid", "legacy", "dangling", "invalid"]
ChangeVerdict = Literal["improved", "regressed", "unchanged", "missing", "inconclusive"]

#: 可比性失败的原因码（顺序即响应中的输出顺序）。
REASON_PROVENANCE_MISSING = "provenance_missing"
REASON_CONFIG_CHANGED = "config_changed"
REASON_VERIFICATION_UNKNOWN = "verification_unknown"
REASON_VERIFICATION_CHANGED = "verification_changed"
REASON_ENVIRONMENT_UNKNOWN = "environment_unknown"
REASON_ENVIRONMENT_CHANGED = "environment_changed"
REASON_PACKAGE_CHANGED = "package_changed"


class RegressionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunSide(RegressionModel):
    """一侧 run 的证据身份；``binding`` 缺失时 revision 字段为 ``None`` 且不推断。"""

    run_id: str
    attempt: int
    provenance_status: ProvenanceStatus
    design_revision_id: str | None = None
    snapshot_hash: str | None = None
    design_config_hash: str | None = None
    config_hash: str | None = None
    verification_digest: str | None = None
    verification_package: str
    environment_complete: bool
    simulation_status: Literal["PASSED", "FAILED", "UNKNOWN"]


class StageMetric(RegressionModel):
    """一个阶段在该侧的原生证据；字段为 ``None`` 表示该阶段不产生此指标。"""

    status: str
    attempt: int
    tests: int | None = None
    failures: int | None = None
    skipped: int | None = None
    expected_tests: int | None = None
    exit_code: int | None = None
    timed_out: bool | None = None
    line_percent: float | None = None
    toggle_percent: float | None = None
    mutation_score: float | None = None
    formal_mode: str | None = None
    formal_depth: int | None = None
    formal_tasks_passed: int | None = None
    formal_tasks_total: int | None = None


class StageDiff(RegressionModel):
    stage: str
    a: StageMetric | None = None
    b: StageMetric | None = None
    change: ChangeVerdict


class RegressionVerdict(RegressionModel):
    """结论区：``comparable=false`` 时 ``overall`` 恒 ``inconclusive``。"""

    comparable: bool
    simulation: ChangeVerdict
    overall: ChangeVerdict
    #: 固定口径说明（不是证据）：整体结论只看真实 results.xml。
    note: str = ""


class RegressionDiff(RegressionModel):
    schema_version: Literal[1] = REGRESSION_DIFF_SCHEMA_VERSION
    a: RunSide
    b: RunSide
    comparable: bool
    reasons: tuple[str, ...] = ()
    #: 输入是否变化（``design_config_hash`` 不同）；跨 revision 回归是常态。
    design_changed: bool = False
    same_snapshot: bool = False
    stages: tuple[StageDiff, ...] = ()
    verdict: RegressionVerdict
    diff_digest: str = ""

    def computed_digest(self) -> str:
        return text_bundle_digest(self.model_dump(mode="json", exclude={"diff_digest"}))

    def sealed(self) -> RegressionDiff:
        return self.model_copy(update={"diff_digest": self.computed_digest()})


__all__ = [
    "REGRESSION_DIFF_SCHEMA_VERSION",
    "REASON_CONFIG_CHANGED",
    "REASON_ENVIRONMENT_CHANGED",
    "REASON_ENVIRONMENT_UNKNOWN",
    "REASON_PACKAGE_CHANGED",
    "REASON_PROVENANCE_MISSING",
    "REASON_VERIFICATION_CHANGED",
    "REASON_VERIFICATION_UNKNOWN",
    "ChangeVerdict",
    "ProvenanceStatus",
    "RegressionDiff",
    "RegressionVerdict",
    "RunSide",
    "StageDiff",
    "StageMetric",
]
