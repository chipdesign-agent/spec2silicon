"""v2 HTTP 契约（独立前缀 ``/v2``，不改动旧 ``/runs`` 字段与语义）。

刻意收紧的输入面（服务端才是可信边界）：

* RTL 只接受三态：``inline`` 文本（≤64 KiB）、``registered``（注册表 golden）、
  ``generate``（模型生成）；**不接受宿主路径**，也不接受任意 ArtifactRef；
* 请求体没有 ``trusted`` / ``isolation`` 字段：API 提交恒为不可信输入，
  是否隔离由服务端环境与预检决定（拿不到就 503，不允许客户端绕过 Docker）；
* ``spec_source`` 只有 ``registered`` 与 ``llm``；不允许客户端塞入自己的 SPEC
  Artifact 来替换已登记验证契约。
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import BundleTextInput
from app.models.specification import DesignSpec
from app.verification.packages.catalog import VerificationPackage, select_parameters
from app.verification.packages.formal import RegisteredFormalTask
from app.verification.packages.scenes import SceneManifest
from app.workflow.v2.contracts import DesignId
from app.workflow.v2.registry import DesignProfile
from app.workflow.v2.schemas import EdaStageName, WorkflowOptionsV2

MAX_INLINE_RTL_BYTES = 64 * 1024
MAX_REPORT_BYTES = 8 * 1024 * 1024

#: API 状态比域模型多出 ``ERROR``（未预期异常）与 ``INTERRUPTED``（进程重启恢复）。
ApiRunStatusV2 = Literal[
    "PENDING", "RUNNING", "PASSED", "FAILED", "BLOCKED", "INTERRUPTED", "ERROR"
]
TERMINAL_STATUSES: frozenset[str] = frozenset(
    {"PASSED", "FAILED", "BLOCKED", "INTERRUPTED", "ERROR"}
)


class ApiV2Model(BaseModel):
    """API 层统一拒绝未知字段：拼错的开关不能被静默忽略。"""

    model_config = ConfigDict(extra="forbid")


class InlineRTLInput(ApiV2Model):
    kind: Literal["inline"] = "inline"
    text: str = Field(min_length=1, max_length=MAX_INLINE_RTL_BYTES)

    @field_validator("text")
    @classmethod
    def utf8_limit(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_INLINE_RTL_BYTES:
            raise ValueError("inline超过64 KiB；较大或多文件工程请使用bundle")
        return value


class RegisteredRTLInput(ApiV2Model):
    kind: Literal["registered"] = "registered"


class GenerateRTLInput(ApiV2Model):
    kind: Literal["generate"] = "generate"


ApiRTLInput = Annotated[
    InlineRTLInput | RegisteredRTLInput | GenerateRTLInput | BundleTextInput,
    Field(discriminator="kind")
]


class V2ResumeInput(ApiV2Model):
    """续跑声明：只给 base run 与入口阶段，不接受任何 ArtifactRef。"""

    base_run_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    stage: Literal["design", "verify", "eda"]
    #: 仅 eda 入口可用：只重跑其中一部分已启用的工具证据阶段。
    eda_stages: tuple[EdaStageName, ...] | None = None

    @model_validator(mode="after")
    def narrow_only_for_eda(self) -> Self:
        if self.eda_stages is not None and self.stage != "eda":
            raise ValueError("只有 eda 入口可以收窄 EDA 阶段")
        return self


class V2RunRequest(ApiV2Model):
    design: DesignId
    requirement: str = Field(min_length=8, max_length=4000)
    #: None 表示沿用默认：非续跑用注册表 golden，续跑用 base run 的候选 RTL。
    rtl: ApiRTLInput | None = None
    spec_source: Literal["registered", "llm", "structured"] = "registered"
    specification: DesignSpec | None = None
    verification_package: VerificationPackage = "legacy"
    parameters: dict[str, StrictInt] | None = None
    llm_mode: Literal["live", "record", "replay"] | None = None
    #: None 表示沿用默认：非续跑用 WorkflowOptionsV2 默认值，续跑用 base run 的选项。
    options: WorkflowOptionsV2 | None = None
    resume: V2ResumeInput | None = None

    @field_validator("requirement")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if len(value.strip()) < 8:
            raise ValueError("需求不能是空白或过短文本")
        return value

    @model_validator(mode="after")
    def resume_consistency(self) -> Self:
        selected = select_parameters(self.design, self.verification_package, self.parameters)
        if (
            self.options is not None
            and self.options.mutation
            and self.verification_package != "enhanced-v1"
            and self.resume is None
        ):
            raise ValueError("独立 mutation 只支持显式 enhanced-v1")
        if (self.spec_source == "structured") != (self.specification is not None):
            raise ValueError("structured来源必须且只能附带结构化规格")
        if isinstance(self.rtl, BundleTextInput) and (
            self.rtl.top != self.design or self.rtl.parameters != selected
        ):
            raise ValueError("bundle顶层和参数必须与所选设计验证契约一致")
        if self.resume is None:
            return self
        if self.spec_source != "registered":
            raise ValueError("续跑不接受客户端指定 spec_source：规格一律来自 base run")
        if isinstance(self.rtl, RegisteredRTLInput):
            raise ValueError("续跑请省略 rtl 以沿用 base RTL，或显式提供 inline / generate")
        return self


class V2RerunRequest(ApiV2Model):
    """在既有 run 上续跑：只需入口阶段，其余（需求 / 规格 / 选项）从 base run 继承。"""

    stage: Literal["design", "verify", "eda"]
    #: 仅 eda 入口：只重跑这些已启用的 EDA 阶段；None 表示全部已启用阶段。
    eda_stages: tuple[EdaStageName, ...] | None = None
    rtl: ApiRTLInput | None = None
    options: WorkflowOptionsV2 | None = None

    @model_validator(mode="after")
    def narrow_only_for_eda(self) -> Self:
        if self.eda_stages is not None and self.stage != "eda":
            raise ValueError("只有 eda 入口可以收窄 EDA 阶段")
        return self


class ArtifactViewV2(ApiV2Model):
    name: str
    version: int
    filename: str
    checksum: str
    size_bytes: int
    media_type: str
    kind: ArtifactKind
    uri: str

    @classmethod
    def from_ref(cls, ref: ArtifactRef) -> ArtifactViewV2:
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


class ArtifactSearchItemV2(ArtifactViewV2):
    """跨 run 检索结果：Artifact 视图 + 所属 run 的身份与状态。"""

    run_id: str
    design: DesignId
    run_status: ApiRunStatusV2
    submitted_at: datetime


class ArtifactSearchPageV2(ApiV2Model):
    """跨 run 检索结果：只含元信息，下载仍走单 run 的 Artifact 路由。"""

    items: list[ArtifactSearchItemV2]
    #: 扫描范围内的命中总数（可能大于 items 长度）
    total: int
    #: 本轮实际扫描的 run 数与本轮扫描上限
    scanned_runs: int
    scanned_limit: int
    #: 为 true 表示还有未扫描的 run，或结果被 limit 截断
    truncated: bool


# --------------------------------------------------------------------------- 设计


class PortViewV2(ApiV2Model):
    name: str
    direction: Literal["input", "output", "inout"]
    width: int


class ParameterViewV2(ApiV2Model):
    name: str
    value: int | str


class ClockViewV2(ApiV2Model):
    name: Literal["main", "write", "read"]
    clock: str
    edge: Literal["posedge"]
    reset: str
    reset_active: Literal[0, 1]
    reset_timing: Literal["synchronous", "asynchronous"]


class FormalTaskViewV2(ApiV2Model):
    name: str
    mode: Literal["bmc", "prove", "cover"]
    depth: int
    path: str
    engine: str | None = None
    manifest: RegisteredFormalTask | None = None


class DesignViewV2(ApiV2Model):
    design: DesignId
    top: str
    level: Literal["L0", "L1", "L2", "L3", "L4"]
    ports: list[PortViewV2]
    parameters: list[ParameterViewV2]
    clocks: list[ClockViewV2]
    visible_test: str
    visible_tests: int
    hidden_tests: int
    formal_tasks: list[FormalTaskViewV2]
    reference_model: str
    spec_path: str
    golden_rtl: str
    profile_digest: str
    verification_package: VerificationPackage = "legacy"
    additional_suites: list[dict] = Field(default_factory=list)
    scene_manifest: str | None = None

    @classmethod
    def from_profile(cls, profile: DesignProfile) -> DesignViewV2:
        return cls(
            design=profile.design,
            top=profile.top,
            level=profile.level,
            ports=[
                PortViewV2(name=port.name, direction=port.direction, width=port.width)
                for port in profile.ports
            ],
            parameters=[
                ParameterViewV2(name=item.name, value=item.value)
                for item in profile.parameters
            ],
            clocks=[
                ClockViewV2(
                    name=item.name,
                    clock=item.clock,
                    edge=item.edge,
                    reset=item.reset,
                    reset_active=item.reset_active,
                    reset_timing=item.reset_timing,
                )
                for item in profile.clocks
            ],
            visible_test=profile.visible.path,
            visible_tests=profile.visible.expected_tests,
            hidden_tests=profile.hidden.expected_tests,
            formal_tasks=[
                FormalTaskViewV2(
                    name=item.name, mode=item.mode, depth=item.depth, path=item.path,
                    engine=None if item.manifest is None else item.manifest.engine,
                    manifest=item.manifest,
                )
                for item in profile.formal_tasks
            ],
            reference_model=profile.reference_model,
            spec_path=profile.spec_path,
            golden_rtl=profile.golden_rtl,
            profile_digest=profile.digest(),
            verification_package=profile.verification_package,
            additional_suites=[suite.model_dump(mode="json") for suite in profile.additional_suites],
            scene_manifest=profile.scene_manifest,
        )


class DesignListV2(ApiV2Model):
    items: list[DesignViewV2]
    total: int


class DesignConfigurationV2(ApiV2Model):
    profile: DesignViewV2
    specification: DesignSpec
    parameter_values: dict[str, list[int]]
    scene_matrix: SceneManifest | None = None


# --------------------------------------------------------------------------- 运行


class RunSummaryV2(ApiV2Model):
    run_id: str
    design: DesignId
    status: ApiRunStatusV2
    submitted_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    isolation: dict = Field(default_factory=dict)
    artifact_count: int = 0
    counts: str | None = None


class RunDetailV2(RunSummaryV2):
    #: 服务重启后恢复的记录没有原始请求；此时为 None，不编造
    request: V2RunRequest | None = None
    report: dict | None = None
    report_artifact: ArtifactViewV2 | None = None
    errors: list[dict] = Field(default_factory=list)
    history: list[str] = Field(default_factory=list)
    artifacts: list[ArtifactViewV2] = Field(default_factory=list)


class RunListV2(ApiV2Model):
    items: list[RunSummaryV2]
    total: int


API_REVISION_V2 = 3


class InputLimitsV2(ApiV2Model):
    inline_rtl_bytes: int
    bundle_files: int
    source_bytes: int
    bundle_bytes: int
    formal_tasks: int = 12


class RegisteredProfileCapabilityV2(ApiV2Model):
    design: DesignId
    verification_package: VerificationPackage
    specification_version: int
    parameters: dict[str, int]
    parameter_values: dict[str, list[int]]
    formal_tasks: list[FormalTaskViewV2]
    visible_suite_ids: list[str]
    hidden_scene_ids: list[str] = Field(default_factory=list)


class CapabilitiesViewV2(ApiV2Model):
    api_revision: Literal[3] = API_REVISION_V2
    declaration_only: Literal[True] = True
    tools_status: Literal["unknown"] = "unknown"
    signoff: Literal[False] = False
    features: dict[str, bool]
    input_limits: InputLimitsV2
    profiles: list[RegisteredProfileCapabilityV2]


class HealthViewV2(ApiV2Model):
    status: str = "ok"
    api_revision: int = API_REVISION_V2
    version: str
    auth: str
    isolation: dict
    designs: list[DesignId]
    runs: dict
    state: dict
    #: 存储构成（local / minio+mysql）与实时探测结论；不含任何凭据。
    storage: dict = {}


# --------------------------------------------------------------------------- 回归


class ReportRefV2(ApiV2Model):
    """显式提交的回归报告/基线引用；类型与大小在入口处就校验。"""

    artifact: ArtifactRef

    @field_validator("artifact")
    @classmethod
    def report_only(cls, ref: ArtifactRef) -> ArtifactRef:
        if ref.kind is not ArtifactKind.REPORT:
            raise ValueError("必须是 REPORT Artifact")
        if not 0 < ref.size_bytes <= MAX_REPORT_BYTES:
            raise ValueError("报告 Artifact 大小超出预算")
        return ref


class RegressionCompareRequestV2(ApiV2Model):
    report: ArtifactRef
    baseline: ArtifactRef

    @field_validator("report", "baseline")
    @classmethod
    def report_only(cls, ref: ArtifactRef) -> ArtifactRef:
        return ReportRefV2(artifact=ref).artifact


class BaselineDiffViewV2(ApiV2Model):
    case_id: str
    design: DesignId
    suite: Literal["visible", "hidden"]
    seed: int
    category: str
    detail: str = ""


class RegressionCompareViewV2(ApiV2Model):
    report_run_id: str
    baseline_entries: int
    items: list[BaselineDiffViewV2]
    summary: dict[str, int]
    blocking: list[str]


class RegressionBaselineRequestV2(ApiV2Model):
    report: ArtifactRef

    @field_validator("report")
    @classmethod
    def report_only(cls, ref: ArtifactRef) -> ArtifactRef:
        return ReportRefV2(artifact=ref).artifact


class BaselineEntryViewV2(ApiV2Model):
    case_id: str
    design: DesignId
    suite: Literal["visible", "hidden"]
    seed: int
    status: Literal["PASSED", "FAILED"]
    rtl_checksum: str
    verification_digest: str
    candidate_digest: str


class RegressionBaselineViewV2(ApiV2Model):
    run_id: str
    entries: list[BaselineEntryViewV2]
    artifact: ArtifactViewV2


__all__ = [
    "ApiRunStatusV2",
    "ApiV2Model",
    "ArtifactSearchItemV2",
    "ArtifactSearchPageV2",
    "ArtifactViewV2",
    "BaselineDiffViewV2",
    "BaselineEntryViewV2",
    "DesignListV2",
    "DesignViewV2",
    "HealthViewV2",
    "InlineRTLInput",
    "GenerateRTLInput",
    "RegisteredRTLInput",
    "RegressionBaselineRequestV2",
    "RegressionBaselineViewV2",
    "RegressionCompareRequestV2",
    "RegressionCompareViewV2",
    "RunDetailV2",
    "RunListV2",
    "RunSummaryV2",
    "TERMINAL_STATUSES",
    "V2RerunRequest",
    "V2ResumeInput",
    "V2RunRequest",
]
