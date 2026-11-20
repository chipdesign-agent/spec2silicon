"""API 请求/响应模型（只描述 HTTP 契约，不含业务逻辑）。

约定：
* ``extra="forbid"``：拼错的字段直接 422，不静默忽略；
* 路径一律是**相对示例目录**的字符串，绝对路径由服务层拒绝（防目录穿越）；
* 状态枚举与内部 ``RunStatus`` 分开：API 多出 ``PENDING/RUNNING/ERROR/UNKNOWN``，
  其中 ``UNKNOWN`` 明确表示"进程重启后不知道那次运行结果"，不猜。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, IsolationMode


class ApiRunStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    NOT_INSTALLED = "NOT_INSTALLED"
    ERROR = "ERROR"
    UNKNOWN = "UNKNOWN"


class LLMOptions(BaseModel):
    """是否让模型参与各阶段；模型端点/密钥只从环境变量读，请求里不允许出现。"""

    model_config = ConfigDict(extra="forbid")

    generate_spec: bool = False
    generate_rtl: bool = False
    debug: bool = False


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement: str = Field(min_length=8, max_length=4000)
    rtl: str = Field(default="rtl/fifo.sv", min_length=1, max_length=200)
    spec: str | None = Field(default="spec.yaml", max_length=200)
    expected_tests: int = Field(default=7, ge=1, le=64)
    seed: int = Field(default=20261112, ge=0, le=2_147_483_647)
    max_retries: int = Field(default=2, ge=0, le=5)
    isolation: IsolationMode | None = Field(
        default=None, description="不传则取 EDA_ISOLATION；docker 不可用时按策略降级/失败"
    )
    waves: bool = False
    gate_non_rtl: bool = False
    llm: LLMOptions | None = None

    @model_validator(mode="after")
    def _sources_are_consistent(self) -> RunRequest:
        if self.llm is not None and self.llm.generate_spec and self.spec is not None:
            raise ValueError("llm.generate_spec=true 时不能再指定 spec（规格来源互斥）")
        if not self.rtl.strip():
            raise ValueError("rtl 不能为空")
        return self


class ArtifactView(BaseModel):
    """一个 Artifact 版本的可下载视图。"""

    name: str
    version: int
    filename: str
    checksum: str
    size_bytes: int
    media_type: str
    kind: ArtifactKind
    uri: str

    @classmethod
    def from_ref(cls, ref: ArtifactRef) -> ArtifactView:
        return cls(
            name=ref.name,
            version=ref.version,
            filename=ref.filename,
            checksum=ref.checksum,
            size_bytes=ref.size_bytes,
            media_type=ref.media_type,
            kind=ref.kind,
            uri=ref.uri,
        )


class RunSummary(BaseModel):
    run_id: str
    status: ApiRunStatus
    submitted_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    isolation: dict = Field(default_factory=dict)
    artifact_count: int = 0
    counts: str | None = None
    failure_kind: str | None = None


class RunDetail(RunSummary):
    #: 恢复路径（服务重启后从 Artifact 反查）没有原始请求，此时为 None 而不是编造
    request: RunRequest | None = None
    report: dict | None = None
    errors: list[dict] = Field(default_factory=list)
    history: list[str] = Field(default_factory=list)
    artifacts: list[ArtifactView] = Field(default_factory=list)
    llm: dict | None = None


class RunList(BaseModel):
    items: list[RunSummary]
    total: int


class ToolView(BaseModel):
    status: str
    detail: str = ""
    version: str = ""


class HealthView(BaseModel):
    status: str = "ok"
    version: str
    isolation: dict
    tools: dict[str, ToolView]
    auth: str
    llm: dict
    runs: dict
