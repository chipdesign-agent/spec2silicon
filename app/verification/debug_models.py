"""统一 Run 的 Debug 执行契约；checkpoint 只存身份、小状态和 Artifact 引用。"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.models.artifacts import ArtifactRef
from app.models.rtl_bundle import logical_path
from app.workflow.unified.models import Checksum, Contract, Name, StableId

DebugStatus = Literal["QUEUED", "RUNNING", "PROPOSED", "EXHAUSTED", "BLOCKED", "CANCELED"]
DebugPhase = Literal["collect", "infer", "apply", "register", "done"]
TERMINAL_DEBUG = frozenset({"PROPOSED", "EXHAUSTED", "BLOCKED", "CANCELED"})


class DebugEdit(Contract):
    path: str = Field(min_length=1, max_length=240)
    search: str = Field(min_length=1, max_length=16384)
    replace: str = Field(max_length=16384)

    @field_validator("path")
    @classmethod
    def safe_path(cls, value: str) -> str:
        return logical_path(value)


class DebugOutput(Contract):
    """模型只能给精确替换块，不能声明验证结论或提交命令。"""

    rationale: str = Field(min_length=1, max_length=2000)
    evidence_checksums: tuple[Checksum, ...] = Field(min_length=1, max_length=8)
    edits: tuple[DebugEdit, ...] = Field(min_length=1, max_length=6)


class DebugModelPin(Contract):
    mode: Literal["live", "record", "replay"]
    model: str = Field(min_length=1, max_length=200)
    provider_id: str | None = None
    provider_revision: int | None = Field(default=None, ge=1)
    config_digest: Checksum
    max_calls: int = Field(ge=1, le=64)


class DebugCheckpoint(Contract):
    phase: DebugPhase = "collect"
    context: ArtifactRef | None = None
    pending_prompt: ArtifactRef | None = None
    response: ArtifactRef | None = None
    candidate: ArtifactRef | None = None
    history: tuple[ArtifactRef, ...] = Field(default=(), max_length=64)
    feedback: str = Field(default="", max_length=128)


class DebugExecution(Contract):
    run_id: StableId
    stage_id: Name
    status: DebugStatus = "QUEUED"
    base_pin_sha256: Checksum
    manifest_version: int = Field(ge=1)
    model: DebugModelPin
    call_limit: int = Field(ge=1, le=64)
    calls: int = Field(default=0, ge=0, le=64)
    fence: int = Field(default=0, ge=0)
    lease_until: datetime | None = None
    checkpoint: DebugCheckpoint = Field(default_factory=DebugCheckpoint)
    proposal_id: StableId | None = None
    reason: str = Field(default="", max_length=128)
    created_by: str = Field(min_length=1, max_length=191)
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def bounded_state(self) -> DebugExecution:
        if self.calls > self.call_limit or self.call_limit > self.model.max_calls:
            raise ValueError("Debug 调用计数超出冻结预算")
        refs = (self.checkpoint.context, self.checkpoint.pending_prompt, self.checkpoint.response,
                self.checkpoint.candidate, *self.checkpoint.history)
        if any(ref.run_id != self.run_id for ref in refs if ref is not None):
            raise ValueError("Debug checkpoint 引用了其他 Run 的产物")
        if (self.status == "PROPOSED" and self.proposal_id is None
                or self.proposal_id is not None and self.status not in {"PROPOSED", "CANCELED"}):
            raise ValueError("Debug 提案状态与身份不一致")
        return self
