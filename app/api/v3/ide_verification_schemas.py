"""P3 验证侧资源（工作流 / Plan 完整输入 / Simulator Profile / 预检）的 IDE DTO。

与 ``ide_design_schemas.py`` 同一套约定：``IdeModel`` 一律 ``extra="forbid"`` +
``frozen``，正文自带 ``schema`` 判别式，ID 与摘要用正则收窄，不允许前端塞任意串。

为什么这里的字段大多是**强类型**而不是 ``dict``：预检与 Profile 的判定结果直接决定
前端能不能显示「可以跑」，一旦退化成自由字典，前端就会开始猜键名，
而猜出来的能力结论等于伪造结论（红线 1/9）。因此领域服务每个 ``payload()``
的键都在这里落成模型；确实存在两种形状的地方（旧 Plan 的 workflow 块）
用判别式联合表达，而不是强行归一。
"""

from datetime import datetime
from typing import Literal

from pydantic import Field, StrictBool, StrictInt

from app.api.v3.ide_contract import Digest, EntityId, IdeModel
from app.scheduling.models import ResourceRequest
from app.verification.plan_models import PlanInputPin
from app.verification.profile_models import SimulatorProfileSpec
from app.verification.workflow_models import WorkflowGraph

#: DTO 级枚举：与领域 StrEnum 同名取值，但契约不随 Python 类重命名而破坏。
ProfileState = Literal["ready", "not_ready", "unknown"]
ProfileStatusValue = Literal["active", "disabled", "archived"]
VersionStatusValue = Literal["active", "retired"]
NodeReadiness = Literal["ready", "not_ready", "unknown"]
PreflightStateValue = Literal["ready", "blocked", "unknown"]
StageReadinessValue = Literal["ready", "not_ready", "not_installed", "license_unavailable",
                              "unsupported", "unknown"]


# ------------------------------------------------------------------ 工作流

class DiagnosticView(IdeModel):
    """图诊断；``node_id``/``field`` 让前端能定位到画布上的具体控件。"""

    code: str
    level: Literal["error", "warning"]
    message: str
    node_id: str | None = None
    field: str | None = None


class BlockedNodeView(IdeModel):
    """环境判定：节点画得对，但本机/执行链跑不动它。

    与 :class:`DiagnosticView` 分开，是为了让「结构错误」和「环境未就绪」
    在 UI 上不可能被合并成同一种红色（方案 §5.3）。
    """

    node_id: str
    kind: str
    reason: Literal["not_ready", "capability_unknown"]
    message: str


class WorkflowValidationView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    valid: StrictBool
    errors: tuple[DiagnosticView, ...] = ()
    warnings: tuple[DiagnosticView, ...] = ()
    blocked: tuple[BlockedNodeView, ...] = ()
    node_count: StrictInt = Field(ge=0)
    edge_count: StrictInt = Field(ge=0)
    dag_checksum: Digest | None = None
    batches: tuple[tuple[str, ...], ...] = ()
    compiler_version: StrictInt


class WorkflowDraftView(IdeModel):
    """草稿 head；**不含任何实时 Run 状态**（方案 §5.3 第 146 行）。

    没有草稿时返回 ``version=0`` + 占位摘要 + ``graph=None``：ETag 仍由服务端算得出，
    客户端原样回传即可创建第一个版本，不需要额外的「初始化」端点。
    """

    schema_version: Literal[1] = Field(default=1, alias="schema")
    task_id: EntityId
    design_id: EntityId
    version: StrictInt = Field(ge=0)
    checksum: Digest
    semantic_checksum: Digest | None = None
    base_version: StrictInt = Field(ge=0)
    graph: WorkflowGraph | None = None
    message: str = ""
    updated_by: str = ""
    updated_at: datetime | None = None
    validation: WorkflowValidationView | None = None


class WorkflowDraftSaveRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    graph: WorkflowGraph
    message: str = Field(default="", max_length=500)


class WorkflowValidateRequest(IdeModel):
    """``graph`` 省略时校验已存草稿 head：画布未保存也能点「校验」。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    graph: WorkflowGraph | None = None


class WorkflowPublishRequest(IdeModel):
    """发布只带说明：图一律取服务端草稿 head，客户端传不进任何 DAG。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    message: str = Field(default="", max_length=500)


class WorkflowVersionSummaryView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    workflow_version_id: EntityId
    task_id: EntityId
    design_id: EntityId
    version: StrictInt = Field(ge=1)
    checksum: Digest
    dag_checksum: Digest
    compiler_version: StrictInt
    message: str
    created_by: str
    created_at: datetime
    node_count: StrictInt = Field(ge=0)
    edge_count: StrictInt = Field(ge=0)


class WorkflowVersionView(WorkflowVersionSummaryView):
    """已发布版本：图正文 + 服务端编译出的执行顺序。"""

    graph: WorkflowGraph
    stages: tuple[str, ...] = ()


class WorkflowVersionCreatedView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    created: StrictBool
    version: WorkflowVersionView
    validation: WorkflowValidationView


class WorkflowNodeInputPort(IdeModel):
    port: str
    artifact_type: str
    required: StrictBool


class WorkflowNodeOutputPort(IdeModel):
    port: str
    artifact_type: str


class WorkflowCapabilityEntry(IdeModel):
    """节点库条目：端口与配置 JSON Schema 都来自服务端 catalogue。"""

    kind: str
    display: str
    inputs: tuple[WorkflowNodeInputPort, ...] = ()
    outputs: tuple[WorkflowNodeOutputPort, ...] = ()
    execution_stage: str | None = None
    verdict_source: StrictBool
    requires_approval: StrictBool
    requires_simulation_evidence: StrictBool
    consumes_revision: StrictBool
    #: ``unknown`` 只出现在探测失败时；绝不因为「没探测」就报 ready。
    readiness: NodeReadiness
    config_schema: dict[str, object]


class WorkflowCapabilityListView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    items: tuple[WorkflowCapabilityEntry, ...]
    compiler_version: StrictInt


# ------------------------------------------------------- Task 绑定与 Plan 输入

class TaskBindingView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    task_id: EntityId
    design_id: EntityId
    revision_id: EntityId | None = None
    plan_version_id: EntityId | None = None
    workflow_version_id: EntityId | None = None
    simulator_profile_id: EntityId | None = None
    binding_version: StrictInt = Field(ge=0)
    checksum: Digest
    updated_by: str = ""
    updated_at: datetime | None = None


class TaskBindingUpdateRequest(IdeModel):
    """PUT 语义是整体替换：``revision_id`` 必填，其余指针省略即清空。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    revision_id: EntityId
    plan_version_id: EntityId | None = None
    workflow_version_id: EntityId | None = None
    simulator_profile_id: EntityId | None = None


class PlanFullInputView(IdeModel):
    schema_version: Literal[2] = Field(default=2, alias="schema")
    plan_binding_id: EntityId
    task_id: EntityId
    design_id: EntityId
    plan_version_id: EntityId
    pin: PlanInputPin
    checksum: Digest
    created_by: str
    created_at: datetime


class PlanFullInputRequest(IdeModel):
    schema_version: Literal[2] = Field(default=2, alias="schema")
    pin: PlanInputPin


class PlanFullInputCreatedView(IdeModel):
    schema_version: Literal[2] = Field(default=2, alias="schema")
    created: StrictBool
    binding: PlanFullInputView


# ------------------------------------------------------------ Simulator Profile

class ProfileDiagnosticView(IdeModel):
    code: str
    level: Literal["error", "warning"]
    message: str
    field: str | None = None


class ResourceClampView(IdeModel):
    field: str
    requested: StrictInt
    approved: StrictInt
    source: str


class ProfileCapabilitiesView(IdeModel):
    """catalogue 解析出的能力快照；前端据此判断请求是否越界。"""

    simulator: str
    experimental: StrictBool
    local_runnable: StrictBool
    top_level_lang: str
    trace_formats: tuple[str, ...] = ()
    coverage: StrictBool
    stages: tuple[str, ...] = ()
    catalogue_digest: Digest


class ProfileResourcesView(IdeModel):
    approved: ResourceRequest
    requested: ResourceRequest
    clamped: tuple[ResourceClampView, ...] = ()


class ProfileValidationView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    valid: StrictBool
    errors: tuple[ProfileDiagnosticView, ...] = ()
    warnings: tuple[ProfileDiagnosticView, ...] = ()
    simulator: str
    local_runnable: StrictBool
    catalogue_digest: Digest
    availability: ProfileState
    clamped: tuple[ResourceClampView, ...] = ()
    capabilities: ProfileCapabilitiesView
    resources: ProfileResourcesView


class SimulatorProfileView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    profile_id: EntityId
    name: str
    display_name: str
    description: str
    status: ProfileStatusValue
    default_version: StrictInt = Field(ge=0)
    head_version: StrictInt = Field(ge=0)
    version: StrictInt = Field(ge=0)
    checksum: Digest
    created_by: str
    created_at: datetime
    updated_by: str
    updated_at: datetime


class SimulatorProfileCreateRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9._-]{0,63}$")
    display_name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=500)
    spec: SimulatorProfileSpec
    message: str = Field(default="", max_length=500)


class SimulatorProfilePatchRequest(IdeModel):
    """改状态与改元数据互斥：两条写路径的 CAS 前置条件不同，合并会丢保护规则。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)
    default_version: StrictInt | None = Field(default=None, ge=1)
    status: ProfileStatusValue | None = None


class SimulatorProfileVersionRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    spec: SimulatorProfileSpec
    message: str = Field(default="", max_length=500)
    set_default: StrictBool = True


class SimulatorProfileVersionStatusRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    status: VersionStatusValue


class SimulatorProfilePreviewRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    spec: SimulatorProfileSpec


class ProfileVersionView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    profile_version_id: EntityId
    profile_id: EntityId
    version: StrictInt = Field(ge=1)
    simulator: str
    hdl_standard: str
    status: VersionStatusValue
    checksum: Digest
    message: str
    created_by: str
    created_at: datetime
    spec: SimulatorProfileSpec
    capabilities: ProfileCapabilitiesView
    resources: ProfileResourcesView
    local_runnable: StrictBool


class SimulatorProfileDetailView(SimulatorProfileView):
    """head + 默认版本正文 + 当下判定；``availability`` 来自本次探测而非缓存。"""

    default_version_view: ProfileVersionView | None = None
    availability: ProfileState = "unknown"
    validation: ProfileValidationView | None = None


class SimulatorProfileCreatedView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    created: StrictBool
    profile: SimulatorProfileDetailView
    version: ProfileVersionView
    validation: ProfileValidationView


class SimulatorProfileVersionCreatedView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    created: StrictBool
    profile: SimulatorProfileView
    version: ProfileVersionView
    validation: ProfileValidationView


class SimulatorCatalogueEntry(IdeModel):
    """批准目录条目：前端只能从这里选配方，不能自造仿真器名。"""

    catalogue_profile_id: str
    display_name: str
    simulator: str
    experimental: StrictBool
    local_runnable: StrictBool
    trace_formats: tuple[str, ...] = ()
    coverage: StrictBool
    top_level_lang: str
    hdl_standards: tuple[str, ...] = ()
    description: str = ""
    digest: Digest
    availability: ProfileState


class SimulatorCatalogueView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    items: tuple[SimulatorCatalogueEntry, ...]


# ---------------------------------------------------------------- 预检报告

class StageCapabilityView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    stage: str
    state: StageReadinessValue
    code: str
    message: str
    backend: Literal["local", "provider"]
    provider_id: str | None = None
    recipe: str
    max_attempts: StrictInt = Field(ge=1)
    nodes: tuple[str, ...] = ()


class PreflightFindingView(IdeModel):
    code: str
    message: str
    level: Literal["error", "warning"]
    stage: str | None = None
    field: str | None = None


class PreviewWorkflowNodeView(IdeModel):
    node_id: str
    kind: str
    stage: str | None = None


class PreviewWorkflowView(IdeModel):
    """新链路：已发布版本的图投影（含执行顺序），不含任何运行期状态。"""

    workflow_version_id: EntityId
    version: StrictInt = Field(ge=1)
    checksum: Digest
    dag_checksum: Digest
    compiler_version: StrictInt
    stages: tuple[str, ...] = ()
    execution_stages: tuple[str, ...] = ()
    nodes: tuple[PreviewWorkflowNodeView, ...] = ()


class PreviewLegacyWorkflowView(IdeModel):
    """旧 Plan（schema 1 正文）只有 profile 名字与版本号：原样透出，不补造图。"""

    legacy_workflow_profile: str
    legacy_workflow_version: StrictInt | None = None
    legacy_top_module: str | None = None


class PreviewProfileView(IdeModel):
    profile_id: EntityId
    profile_name: str
    profile_version_id: EntityId
    version: StrictInt = Field(ge=1)
    simulator: str
    hdl_standard: str
    catalogue_profile_id: str
    trace_format: str
    coverage: StrictBool
    approved_stages: tuple[str, ...] = ()
    local_runnable: StrictBool
    availability: ProfileState
    checksum: Digest


class ResourceLimitEntryView(IdeModel):
    max: StrictInt
    source: str


class ResourceLimitView(IdeModel):
    cpus: ResourceLimitEntryView
    memory_mib: ResourceLimitEntryView
    timeout_s: ResourceLimitEntryView


class PreviewResourcesView(IdeModel):
    requested: ResourceRequest
    approved: ResourceRequest
    clamped: tuple[ResourceClampView, ...] = ()
    accepted: StrictBool
    limits: ResourceLimitView
    #: 旧 Plan 走的分支：没有 schema 2 完整输入，批准值只是正文资源的重算。
    legacy: StrictBool = False


class PreviewAssetsView(IdeModel):
    """红线 4 的比对结果：``protected_changed`` 非空即不得继续沿用该 Plan 版本。"""

    state: Literal["unknown", "verified", "drifted"]
    file_count: StrictInt = Field(ge=0)
    expected_tests: StrictInt = Field(ge=1)
    protected_digest: Digest
    missing: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    protected_changed: tuple[str, ...] = ()


class VerificationPreviewView(IdeModel):
    """一次预检的完整输入展开；``created_run`` 恒为 ``false``。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    state: PreflightStateValue
    task_id: EntityId
    design_id: EntityId
    plan_version_id: EntityId
    plan_version: StrictInt = Field(ge=1)
    plan_checksum: Digest
    #: 旧 Plan 的预检没有固定 Revision，域层用空串表示「无从确定」；
    #: 这里保持同一表达，避免为了 DTO 好看而伪造一个 Revision ID。
    revision_id: str = Field(pattern=r"^([0-9a-f]{32})?$")
    input_digest: Digest | None = None
    protected_digest: Digest | None = None
    expected_tests: StrictInt | None = Field(default=None, ge=1)
    workflow: PreviewWorkflowView | PreviewLegacyWorkflowView | None = None
    profile: PreviewProfileView | None = None
    resources: PreviewResourcesView | None = None
    assets: PreviewAssetsView | None = None
    stages: tuple[StageCapabilityView, ...] = ()
    blockers: tuple[PreflightFindingView, ...] = ()
    warnings: tuple[PreflightFindingView, ...] = ()
    #: 写死 false：预检端点没有创建 Run 的代码路径，这个字段是给人看的证据。
    created_run: Literal[False]


class VerificationPreviewRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    task_id: EntityId
    plan_version_id: EntityId
    design_revision_id: EntityId


__all__ = [
    "BlockedNodeView",
    "DiagnosticView",
    "NodeReadiness",
    "PlanFullInputCreatedView",
    "PlanFullInputRequest",
    "PlanFullInputView",
    "PreviewAssetsView",
    "PreviewLegacyWorkflowView",
    "PreviewProfileView",
    "PreviewResourcesView",
    "PreviewWorkflowNodeView",
    "PreviewWorkflowView",
    "PreflightFindingView",
    "PreflightStateValue",
    "ProfileCapabilitiesView",
    "ProfileDiagnosticView",
    "ProfileResourcesView",
    "ProfileState",
    "ProfileStatusValue",
    "ProfileValidationView",
    "ProfileVersionView",
    "ResourceClampView",
    "ResourceLimitEntryView",
    "ResourceLimitView",
    "SimulatorCatalogueEntry",
    "SimulatorCatalogueView",
    "SimulatorProfileCreateRequest",
    "SimulatorProfileCreatedView",
    "SimulatorProfileDetailView",
    "SimulatorProfilePatchRequest",
    "SimulatorProfilePreviewRequest",
    "SimulatorProfileVersionCreatedView",
    "SimulatorProfileVersionRequest",
    "SimulatorProfileVersionStatusRequest",
    "SimulatorProfileView",
    "StageCapabilityView",
    "StageReadinessValue",
    "TaskBindingUpdateRequest",
    "TaskBindingView",
    "VersionStatusValue",
    "VerificationPreviewRequest",
    "VerificationPreviewView",
    "WorkflowCapabilityEntry",
    "WorkflowCapabilityListView",
    "WorkflowDraftSaveRequest",
    "WorkflowDraftView",
    "WorkflowNodeInputPort",
    "WorkflowNodeOutputPort",
    "WorkflowPublishRequest",
    "WorkflowValidateRequest",
    "WorkflowValidationView",
    "WorkflowVersionCreatedView",
    "WorkflowVersionSummaryView",
    "WorkflowVersionView",
]
