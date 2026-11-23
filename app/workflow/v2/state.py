"""v2 LangGraph 的小型状态契约；源码、窗口和完整报告只通过 Artifact 引用。"""
from __future__ import annotations

from typing import Annotated, Literal, Self, TypedDict

from pydantic import Field, model_validator

from app.errors import StateContractError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.workflow.v2.contracts import DesignId, FrozenModel, Sha256
from app.workflow.v2.schemas import EdaStageName, RunStatusV2, StageName, StageStatus


class StageRecordV2(FrozenModel):
    stage: StageName
    status: StageStatus
    attempt: int = Field(ge=0, le=5, strict=True)
    rtl_checksum: Sha256 | None = None
    bundle_digest: Sha256 | None = None
    report: ArtifactRef

    @model_validator(mode="after")
    def terminal_record(self) -> Self:
        if self.status in {"PENDING", "RUNNING"}:
            raise ValueError("追加历史只接受已结束的阶段")
        if self.report.kind != ArtifactKind.REPORT:
            raise ValueError("阶段历史必须引用完整阶段报告")
        return self


def merge_artifacts_v2(left: list[ArtifactRef], right: list[ArtifactRef]) -> list[ArtifactRef]:
    merged: dict[str, ArtifactRef] = {}
    for ref in [*(left or []), *(right or [])]:
        if ref.uri in merged and merged[ref.uri] != ref:
            raise StateContractError("同一 Artifact URI 存在冲突，不能静默覆盖")
        merged.setdefault(ref.uri, ref)
    if len(merged) > 512:
        raise StateContractError("工作流引用数量超过状态预算")
    return list(merged.values())


def append_stage_records(
    left: list[StageRecordV2], right: list[StageRecordV2]
) -> list[StageRecordV2]:
    merged: dict[tuple[str, int], StageRecordV2] = {}
    for record in [*(left or []), *(right or [])]:
        key = (record.stage, record.attempt)
        if key in merged and merged[key] != record:
            raise StateContractError("阶段历史冲突，不能覆盖旧轮次")
        merged.setdefault(key, record)
    if len(merged) > 66:
        raise StateContractError("阶段历史超过重试预算")
    return list(merged.values())


class WorkflowStateV2(TypedDict, total=False):
    schema_version: Literal[2]
    run_id: str
    design: DesignId
    status: RunStatusV2
    current_stage: StageName
    attempt: int
    request: ArtifactRef
    profile: ArtifactRef
    specification: ArtifactRef
    rtl: ArtifactRef
    dependency_manifest: ArtifactRef
    debug_context: ArtifactRef
    report: ArtifactRef
    #: Debug 产出的候选 RTL，供下一轮 design 消费；消费后必须置 None。
    pending_candidate: ArtifactRef | None
    #: Debug 决策："retry" 表示带新候选重跑 design，"give_up" 表示直接收尾。
    debug_next_action: Literal["retry", "give_up"] | None
    #: 本次请求显式启用的工具证据阶段（固定顺序）；空表示不跑 EDA。
    eda_stages: tuple[EdaStageName, ...]
    artifacts: Annotated[list[ArtifactRef], merge_artifacts_v2]
    history: Annotated[list[StageRecordV2], append_stage_records]
