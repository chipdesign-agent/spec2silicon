"""失败现场的结构化描述（Phase 3 引入，Phase 5/11 复用）。

设计约束（AGENTS.md）：
* 只放结构化小数据，大文件（日志、波形）仍然通过 ``ArtifactRef`` 引用；
* 失败用例名与计数必须来自真实 ``results.xml``，不得由 LLM 总结代替；
* 该对象会被序列化成 JSON Artifact（``failure_context``），供调试阶段读取。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.artifacts import ArtifactRef
from app.models.enums import FailureKind, Verdict
from app.models.results import SimulationCounts

FailedTestKind = Literal["failure", "error"]


class FailedTest(BaseModel):
    """results.xml 中一个真实失败用例（名字与消息都来自文件）。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    kind: FailedTestKind = "failure"
    message_head: str = ""


class FailureContext(BaseModel):
    """一次失败的完整现场（结构化，不含日志全文）。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str = Field(min_length=1)
    design: str = Field(min_length=1)
    rtl: str = Field(min_length=1, description="相对 example_dir 的 RTL 路径")
    verdict: Verdict
    failure_kind: FailureKind
    counts: SimulationCounts
    failed_tests: list[FailedTest] = Field(default_factory=list)
    results_xml: ArtifactRef | None = None
    log: ArtifactRef | None = None
    seed: int | None = None
    debug_round: int = Field(
        default=0, ge=0, description="第几轮 debug 决策（1 起，0=未进入调试）"
    )
    notes: tuple[str, ...] = ()

    @property
    def failed_count(self) -> int:
        return len(self.failed_tests)