"""形式报告与工具可用性分离，形式结论永不作为仿真结论。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.artifacts import ArtifactRef
from app.models.enums import ToolStatus


class FormalReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tasks: tuple[str, ...]
    mode: Literal["bmc", "prove", "cover"]
    status: Literal["PASS", "FAIL", "UNKNOWN", "ERROR"] | None = None
    tool_status: ToolStatus
    engine: str = "smtbmc z3"
    depth: int = Field(gt=0)
    isolation: Literal["none", "docker"]
    workspace: str
    reason: str = ""
    status_artifact: ArtifactRef | None = None
    log_artifact: ArtifactRef | None = None
    archive_artifact: ArtifactRef | None = None
    environment_artifact: ArtifactRef | None = None
    execution_artifact: ArtifactRef | None = None
    input_artifacts: tuple[ArtifactRef, ...] = ()
    engine_log_artifacts: tuple[ArtifactRef, ...] = ()
    trace_artifacts: tuple[ArtifactRef, ...] = ()
    assertion_count: int | None = Field(default=None, ge=0)
    cover_count: int | None = Field(default=None, ge=0)
    assertion_check_artifact: ArtifactRef | None = None
    #: 本次实际参与证明的 RTL 副本；候选输入时 checksum 必须与请求候选一致。
    rtl: ArtifactRef | None = None
    rtl_source: Literal["golden", "candidate"] = "golden"
    #: formal-history.zip 的实际收录量；超过上限时只截断归档，不改形式结论。
    archive_files: int = Field(default=0, ge=0)
    archive_bytes: int = Field(default=0, ge=0)
    archive_complete: bool = True
    simulation_pass: Literal[False] = False
