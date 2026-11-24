"""统一运行投影（阶段 4a）：来源、生命周期、结论与阶段证据的唯一契约。

设计边界：

* **生命周期与 verdict 分离**：``lifecycle`` 只描述运行走到哪一步，
  ``verdict`` 只描述已有证据支持什么结论；Pending/Running 没有 verdict，
  Interrupted 也不能被当成 FAILED；
* **来源显式**：MySQL 承载的 v2 历史与企业 job/execution 不拼成同一次执行；
  ``scope`` 只来自平台归属，未映射历史保持 ``None``，不参与企业查询；
* **历史不重验**：``revalidated`` 恒为 ``False``（阶段 4a 只搬运原值），
  ``delivery_complete`` 只在解析出完整 ``WorkflowReportV2`` 时为真；
* **企业仿真通过不等于完整交付**：企业 job 只有原生 XML 证据，没有完整
  v2 报告，因此不能补造阶段结论或 Canvas；
* 投影里只放小元数据与 ``ArtifactRef``，不放日志、RTL 或报告正文。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.artifacts import ArtifactRef
from app.security.scope import ResourceScope


class RunSource(StrEnum):
    """运行来源；不同来源的 run_id 语义不同，不能互相套用。"""

    #: 兼容阶段 4a 的公开值；当前 v2 元数据由 MySQL platform_runs 承载。
    V2_SQLITE = "v2_sqlite"
    ENTERPRISE_JOB = "enterprise_job"


class RunLifecycle(StrEnum):
    """运行生命周期；与结论分开，避免把未结束/中断误报成失败。"""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    FINISHED = "FINISHED"
    INTERRUPTED = "INTERRUPTED"


class RunVerdict(StrEnum):
    """来源记录里已经存在的结论；阶段 4a 不重新推导。"""

    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    CANCELED = "CANCELED"
    TIMEOUT = "TIMEOUT"
    OOM = "OOM"
    ERROR = "ERROR"


class VerdictSource(StrEnum):
    """结论出处；``NONE`` 表示还没有任何结论。"""

    ARCHIVED_REPORT = "archived_report"
    RECORDED_STATUS = "recorded_status"
    NATIVE_RESULTS_XML = "native_results_xml"
    NONE = "none"


class ProjectedStage(BaseModel):
    """一个阶段的历史证据；``status`` 原样保留来源值，不重新判定。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    stage: str = Field(min_length=1, max_length=32)
    status: str = Field(min_length=1, max_length=32)
    attempt: int = Field(default=0, ge=0, le=999)
    executed: bool = False
    rtl_checksum: str | None = None
    reason: str | None = None
    artifacts: tuple[ArtifactRef, ...] = ()


class RunProjection(BaseModel):
    """一次运行在统一查询里的只读快照（来源快照，不是新的执行记录）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: RunSource
    run_id: str = Field(min_length=1, max_length=128)
    #: 只来自平台归属映射；未映射历史为 ``None``，不属于任何企业工作区。
    scope: ResourceScope | None = None
    attempt: int = Field(default=1, ge=1, le=999)
    #: 来源快照 revision 固定为 1；不再由投影表递增。
    revision: int = Field(default=1, ge=1)
    lifecycle: RunLifecycle
    verdict: RunVerdict | None = None
    verdict_source: VerdictSource = VerdictSource.NONE
    #: 阶段 4a 不重新验证历史结论；恒为 False。
    revalidated: bool = False
    #: 只有解析出完整 v2 报告才算完整交付；企业仿真通过时为 False。
    delivery_complete: bool = False
    #: 来源里的原始状态字符串，便于逐条对账时保留原文。
    source_status: str = Field(min_length=1, max_length=32)
    design: str = ""
    requirement: str = ""
    #: 企业续跑链路的 base run；v2 历史为 ``None``。
    base_run_id: str | None = None
    submitted_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    stages: tuple[ProjectedStage, ...] = ()
    report: ArtifactRef | None = None
    artifacts: tuple[ArtifactRef, ...] = ()
    errors: tuple[dict[str, object], ...] = ()
    history: tuple[str, ...] = ()
    isolation: dict[str, object] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _consistent(self) -> RunProjection:
        if (self.verdict is None) != (self.verdict_source is VerdictSource.NONE):
            raise ValueError("verdict 与 verdict_source 必须同时存在或同时为空")
        if self.delivery_complete and self.verdict_source is not VerdictSource.ARCHIVED_REPORT:
            raise ValueError("完整交付必须来自已归档的 v2 报告")
        if self.source is RunSource.V2_SQLITE and self.revalidated:
            raise ValueError("历史 v2 结论不得在投影层标记为已重验")
        if self.source is RunSource.V2_SQLITE and self.base_run_id is not None:
            raise ValueError("v2 历史不携带企业 base_run_id")
        return self

    @property
    def is_legacy(self) -> bool:
        return self.source is RunSource.V2_SQLITE

    @property
    def artifact_count(self) -> int:
        return len(self.artifacts)

    @property
    def terminal(self) -> bool:
        return self.lifecycle in (RunLifecycle.FINISHED, RunLifecycle.INTERRUPTED)


__all__ = [
    "ProjectedStage",
    "RunLifecycle",
    "RunProjection",
    "RunSource",
    "RunVerdict",
    "VerdictSource",
]
