"""v3 企业 API 的请求/响应模型（A/C/D/E 批）。

约束：

* 请求体一律 ``extra="forbid"``：客户端不能塞进未声明字段（例如伪造 owner）；
* 工作区身份（owner）由服务端从数据库解析，请求里只有 ID；
* 响应只暴露授权后可见的最小字段，不返回哈希、令牌明文（签发时除外）与 IdP 原始声明；
* 注册表只暴露 ``secret_ref`` 是否存在，不回传引用名；证据 checksum 由独立入口登记。
* 协议端点不回传私网例外原文（可能描述内网拓扑）；插件与发布只暴露审核结论，
  客户端不能提交 status/审核人等字段。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, StrictInt, field_validator, model_validator

from app.canvas.models import (
    GRAPH_REVISION_PATTERN,
    MAX_DIFF_CHARS,
    MAX_INSTRUCTION_BYTES,
    MAX_PATCH_FILES,
    MIN_INSTRUCTION_CHARS,
    NODE_ID_PATTERN,
    PatchChange,
    PatchProposal,
    ReproductionManifest,
    RerunPlan,
)
from app.design.models import DESIGN_KEY_RE, DesignDraftBody
from app.design.service import MESSAGE_LIMIT
from app.models.artifacts import ArtifactRef, normalize_checksum
from app.models.design_snapshot import ConstraintDigest, DeclaredPort, DesignConfiguration
from app.persistence.legacy_store import LEGACY_RUN_ID_PATTERN
from app.protocols.models import (
    ENDPOINT_ID_PATTERN,
    MAX_ALLOWED_HOSTS,
    MAX_MANIFEST_COMMANDS,
    MAX_MANIFEST_PROFILES,
    MAX_REDIRECTS,
    MAX_SCHEMA_BYTES,
    ComponentRelease,
    EndpointApproval,
    EndpointDecision,
    EndpointState,
    EndpointTarget,
    PluginManifest,
    PluginStatus,
    ProtocolKind,
    ReleaseKind,
    SchemaBudgetResult,
)
from app.registry.models import (
    ENTRY_ID_PATTERN,
    HEALTH_TTL_MAX_S,
    HEALTH_TTL_S,
    IDENTIFIER_PATTERN,
    MAX_CAPABILITIES,
    MAX_FORMAL_TASKS,
    MAX_PARAM_CHOICES,
    MAX_PARAMS,
    PARAM_VALUE_PATTERN,
    SHA256_PATTERN,
    Ecosystem,
    EntryKind,
    EntryStatus,
    FormalMode,
    FormalTaskRef,
    HealthRecord,
    HealthState,
    ParamKind,
    ParamSpec,
    RegistryCandidate,
    RegistryEntry,
    RegistryRevision,
    RouteDecision,
    RouteRequest,
    SourceKind,
    Stage,
    ToolBinding,
    ToolCapability,
    Transport,
    utcnow,
)
from app.scheduling.models import (
    PRESETS,
    ClampEntry,
    JobOutcome,
    JobState,
    ResourcePreset,
    ResourceRequest,
)
from app.security.authorization import AuditEvent, WorkspaceVisibility
from app.security.identity import PrincipalKind
from app.security.scope import SCOPE_ID_PATTERN, SUBJECT_PATTERN, ResourceScope, Role
from app.verification.task_models import TASK_KEY_RE, VerificationPlanBody, VerificationTaskStatus
from app.workflow.unified.models import Name, StableId, VerilogName

if TYPE_CHECKING:  # pragma: no cover - 仅类型
    from app.canvas.store import CanvasProposalRecord
    from app.design.file_index import IndexComparison, IndexedFile, RebuildReport
    from app.design.models import CommitResult, DesignRecord, DesignRevisionRecord, DraftState
    from app.design.proposal_link import LinkedProposal
    from app.design.service import RevisionSnapshot
    from app.events.store import RunEvent
    from app.sandbox.models import ResourceSample
    from app.sandbox.storage import ExecutionRecord
    from app.scheduling.models import JobRecord
    from app.settings.providers import ProviderRecord
    from app.settings.store import SettingRecord
    from app.verification.task_models import VerificationPlanVersionRecord, VerificationTaskSummary

#: 作业命令名与 stage：只允许小写标识符，不接受自由文本。
JOB_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
#: 注册表 adapter/parser：允许连字符（与领域模型同规则）。
ADAPTER_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
#: 健康结论来源：简单标识，不得含空格与控制字符。
HEALTH_SOURCE_PATTERN = re.compile(r"^[a-z][a-z0-9_.:-]{0,63}$")
MAX_JOB_PARAMS = 32
MAX_PARAM_CHARS = 256


def _scope_id(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not SCOPE_ID_PATTERN.match(candidate):
        raise ValueError(
            "必须是 1..24 位小写字母/数字/下划线/连字符，且以字母或数字开头"
        )
    return candidate


def _optional_scope_id(value: str | None) -> str | None:
    return None if value is None else _scope_id(value)


class V3Model(BaseModel):
    """v3 模型的公共配置。"""

    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- 健康


class HealthViewV3(V3Model):
    """公开健康信息：只说明"配置了什么"，不暴露主机、库名与密钥状态细节。"""

    version: str
    mode: str = "enterprise"
    #: 鉴权入口：oidc / local_token / none；前端据此显示开发模式警示。
    auth: str = "oidc"
    oidc_configured: bool
    local_login_available: bool = False
    storage_backend: str
    session_ttl_s: int
    private_break_glass: bool
    legacy_api: bool = False


# --------------------------------------------------------------------------- 会话


class RoleView(V3Model):
    """一条生效的角色绑定（前端用于显示可操作范围）。"""

    tenant: str
    project: str | None = None
    workspace: str | None = None
    owner: str | None = None
    level: str
    role: Role

    @classmethod
    def from_scope(cls, scope: ResourceScope, role: Role) -> RoleView:
        return cls(
            tenant=scope.tenant,
            project=scope.project,
            workspace=scope.workspace,
            owner=scope.owner,
            level=scope.level.value,
            role=role,
        )


class SpaceViewV3(V3Model):
    """前端空间切换器条目。"""

    tenant: str
    tenant_name: str = ""
    project: str | None = None
    project_name: str | None = None
    workspace: str | None = None
    workspace_name: str | None = None
    owner: str | None = None
    visibility: WorkspaceVisibility | None = None
    role: Role

    @property
    def scope_key(self) -> str:
        return f"{self.tenant}/{self.project or ''}/{self.workspace or ''}"


class SessionViewV3(V3Model):
    subject: str
    kind: PrincipalKind
    display_name: str | None = None
    issuer: str = ""
    via: str = Field(description="session / service_token / local_token / local")
    expires_at: datetime | None = None
    csrf_token: str | None = Field(
        default=None, description="仅 Cookie 会话返回；服务令牌不使用 CSRF"
    )
    roles: list[RoleView] = Field(default_factory=list)
    spaces: list[SpaceViewV3] = Field(default_factory=list)
    instance_admin: bool = False
    auth_method: str = ""
    restricted: bool = False


# --------------------------------------------------------------------------- 空间


class SpaceListV3(V3Model):
    items: list[SpaceViewV3]
    total: int


class ProjectCreateRequest(V3Model):
    tenant: str
    project: str
    display_name: str = ""

    @field_validator("tenant", "project")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("display_name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        candidate = value.strip()
        if len(candidate) > 200:
            raise ValueError("display_name 不能超过 200 字符")
        return candidate


class WorkspaceCreateRequest(V3Model):
    tenant: str
    project: str
    workspace: str
    display_name: str = ""
    owner: str | None = Field(
        default=None,
        description="缺省为当前主体；代他人创建需要项目管理员权限",
    )
    visibility: WorkspaceVisibility = WorkspaceVisibility.PRIVATE

    @field_validator("tenant", "project", "workspace")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("owner")
    @classmethod
    def _check_owner(cls, value: str | None) -> str | None:
        if value is None:
            return None
        candidate = value.strip()
        if not candidate.startswith("user:") or not SUBJECT_PATTERN.fullmatch(candidate):
            raise ValueError("owner 必须是用户主体")
        return candidate

    @field_validator("display_name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        candidate = value.strip()
        if len(candidate) > 200:
            raise ValueError("display_name 不能超过 200 字符")
        return candidate


class SimpleOk(V3Model):
    ok: bool = True
    detail: str = ""


# --------------------------------------------------------------------------- 成员


class MemberLookupRequest(V3Model):
    tenant: str
    project: str | None = None
    workspace: str | None = None
    username: str = Field(min_length=1, max_length=64)


class MemberAccount(V3Model):
    subject: str
    username: str


class MembershipRequest(V3Model):
    subject: str
    tenant: str
    project: str | None = None
    workspace: str | None = None
    role: Role
    expected_role: Role | Literal["absent"] | None = None

    @field_validator("tenant")
    @classmethod
    def _check_tenant(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("project", "workspace")
    @classmethod
    def _check_optional_ids(cls, value: str | None) -> str | None:
        return _optional_scope_id(value)

    @field_validator("subject")
    @classmethod
    def _check_subject(cls, value: str) -> str:
        candidate = value.strip()
        if not SUBJECT_PATTERN.match(candidate):
            raise ValueError("subject 必须是 user:/service: 形式")
        return candidate


class MembershipViewV3(V3Model):
    subject: str
    account_name: str | None = None
    role: Role
    source: str
    scope_key: str


class MembershipListV3(V3Model):
    items: list[MembershipViewV3]
    total: int


class VisibilityRequest(V3Model):
    tenant: str
    project: str
    workspace: str
    visibility: WorkspaceVisibility

    @field_validator("tenant", "project", "workspace")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return _scope_id(value)


# --------------------------------------------------------------------------- 服务令牌


class ServiceTokenRequest(V3Model):
    subject: str
    tenant: str
    project: str
    workspace: str
    role: Role = Role.DEVELOPER
    ttl_s: int = Field(default=90 * 24 * 3600, ge=300, le=90 * 24 * 3600)

    @field_validator("tenant", "project", "workspace")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("subject")
    @classmethod
    def _check_subject(cls, value: str) -> str:
        candidate = value.strip()
        if not candidate.startswith("service:") or len(candidate) > 128:
            raise ValueError("服务令牌主体必须是 service: 前缀且不超过 128 字符")
        return candidate

    @field_validator("role")
    @classmethod
    def _check_role(cls, value: Role) -> Role:
        if value not in {Role.VIEWER, Role.DEVELOPER}:
            raise ValueError("服务令牌只允许 viewer/developer 角色")
        return value


class ServiceTokenCreatedV3(V3Model):
    token_id: str
    token: str = Field(description="只在此刻返回一次；服务端只保存哈希")
    subject: str
    scope_key: str
    role: Role
    expires_at: datetime


# --------------------------------------------------------------------------- 审计


class AuditListV3(V3Model):
    items: list[AuditEvent]
    total: int


# --------------------------------------------------------------------------- 历史与产物


class LegacyMappingRequest(V3Model):
    tenant: str
    project: str
    workspace: str
    legacy_run_id: str
    note: str = ""

    @field_validator("tenant", "project", "workspace")
    @classmethod
    def _check_ids(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("legacy_run_id")
    @classmethod
    def _check_run_id(cls, value: str) -> str:
        candidate = value.strip()
        if not LEGACY_RUN_ID_PATTERN.match(candidate):
            raise ValueError("legacy_run_id 非法")
        return candidate

    @field_validator("note")
    @classmethod
    def _check_note(cls, value: str) -> str:
        return value.strip()[:200]


class LegacyMappingView(V3Model):
    legacy_run_id: str
    tenant: str
    project: str
    workspace: str
    owner: str
    mapped_by: str
    note: str = ""
    mapped_at: datetime


class LegacyMappingList(V3Model):
    items: list[LegacyMappingView]
    total: int


class ArtifactListView(V3Model):
    """企业 run 命名空间下的 Artifact 引用；``run_id`` 是带作用域的实际存储键。"""

    run_id: str
    attempt: int
    items: list[ArtifactRef]
    total: int


# --------------------------------------------------------------------------- 作业与执行（C 批）


class JobSubmitRequest(V3Model):
    """作业提交：客户端只能选择部署登记的命令名，不能携带 argv。"""

    command: str = Field(min_length=1, max_length=32, pattern=JOB_NAME_PATTERN.pattern)
    design_revision_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    stage: str = Field(
        default="run", min_length=1, max_length=32, pattern=JOB_NAME_PATTERN.pattern
    )
    params: dict[str, str] = Field(default_factory=dict)
    resources: ResourceRequest = Field(
        default_factory=lambda: PRESETS[ResourcePreset.STANDARD]
    )
    accept_clamp: bool = False
    priority: int = Field(default=0, ge=-100, le=100)

    @field_validator("params")
    @classmethod
    def _check_params(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > MAX_JOB_PARAMS:
            raise ValueError(f"params 最多 {MAX_JOB_PARAMS} 项")
        for key, item in value.items():
            if not JOB_NAME_PATTERN.match(key):
                raise ValueError(f"参数名非法：{key}")
            if not isinstance(item, str) or len(item) > MAX_PARAM_CHARS:
                raise ValueError(f"参数值必须是 <= {MAX_PARAM_CHARS} 字符的字符串")
            if any(ord(char) < 0x20 for char in item):
                raise ValueError("参数值不得包含控制字符")
        return value


class JobView(V3Model):
    """作业视图：不返回 argv 与 fencing token（内部调度状态）。"""

    job_id: str
    tenant: str
    project: str
    workspace: str
    subject: str
    state: JobState
    outcome: JobOutcome | None = None
    reason: str = ""
    priority: int = 0
    requested: ResourceRequest
    approved: ResourceRequest
    clamped: dict[str, ClampEntry] = Field(default_factory=dict)
    base_run_id: str | None = None
    attempt: int = 1
    worker_id: str | None = None
    host_id: str | None = None
    queued_at: datetime
    deadline_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @classmethod
    def from_record(cls, job: JobRecord) -> JobView:
        return cls(
            job_id=job.job_id,
            tenant=job.scope.tenant,
            project=job.scope.project or "",
            workspace=job.scope.workspace or "",
            subject=job.subject,
            state=job.state,
            outcome=job.outcome,
            reason=job.reason,
            priority=job.priority,
            requested=job.requested,
            approved=job.approved,
            clamped=job.clamped,
            base_run_id=job.base_run_id,
            attempt=job.attempt,
            worker_id=job.worker_id,
            host_id=job.host_id,
            queued_at=job.queued_at,
            deadline_at=job.deadline_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )


class JobSubmitResponse(V3Model):
    """202 响应：``created=false`` 表示幂等键命中已有作业。"""

    job: JobView
    created: bool
    clamped: dict[str, ClampEntry] = Field(default_factory=dict)
    run_id: str | None = None


class JobListView(V3Model):
    items: list[JobView]
    total: int


class JobCancelResponse(V3Model):
    job: JobView
    canceled: bool
    detail: str = ""


class RunEventView(V3Model):
    run_id: str
    seq: int = Field(ge=1)
    kind: str
    payload: dict[str, object] = Field(default_factory=dict)
    job_id: str | None = None
    created_at: datetime

    @classmethod
    def from_event(cls, event: RunEvent) -> RunEventView:
        return cls(
            run_id=event.run_id,
            seq=event.seq,
            kind=event.kind,
            payload=event.payload,
            job_id=event.job_id,
            created_at=event.created_at,
        )


class RunEventPage(V3Model):
    """轮询兜底：SSE 不可用时按 ``after_seq`` 增量拉取。"""

    run_id: str
    items: list[RunEventView]
    latest_seq: int


class ResourceSampleView(V3Model):
    sampled_at: datetime
    cpu_percent: float | None = None
    cpus_used: float | None = None
    memory_used_mib: int | None = None
    memory_limit_mib: int | None = None
    pids: int | None = None
    sampled_max: bool = False

    @classmethod
    def from_sample(cls, sample: ResourceSample) -> ResourceSampleView:
        return cls(
            sampled_at=sample.sampled_at,
            cpu_percent=sample.cpu_percent,
            cpus_used=sample.cpus_used,
            memory_used_mib=sample.memory_used_mib,
            memory_limit_mib=sample.memory_limit_mib,
            pids=sample.pids,
            sampled_max=sample.sampled_max,
        )


class ExecutionView(V3Model):
    execution_id: str
    job_id: str
    attempt: int
    stage: str
    state: str
    exit_code: int | None = None
    failure_class: str | None = None
    oom_killed: bool | None = None
    container_id: str
    container_name: str
    image_reference: str
    image_id: str
    approved_cpus: int
    approved_memory_mib: int
    observed_cpus: float | None = None
    observed_memory_mib: int | None = None
    log_available: bool = False
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @classmethod
    def from_record(cls, record: ExecutionRecord) -> ExecutionView:
        return cls(
            execution_id=record.execution_id,
            job_id=record.job_id,
            attempt=record.attempt,
            stage=record.stage,
            state=record.state.value,
            exit_code=record.exit_code,
            failure_class=(
                None if record.failure_class is None else record.failure_class.value
            ),
            oom_killed=record.oom_killed,
            container_id=record.container_id,
            container_name=record.container_name,
            image_reference=record.image_reference,
            image_id=record.image_id,
            approved_cpus=record.approved_cpus,
            approved_memory_mib=record.approved_memory_mib,
            observed_cpus=record.observed_cpus,
            observed_memory_mib=record.observed_memory_mib,
            log_available=bool(record.log_ref),
            started_at=record.started_at,
            finished_at=record.finished_at,
        )


class ExecutionMetricsView(V3Model):
    """资源面板数据：``peak_basis`` 明确标出峰值来自采样而非内核统计。"""

    execution: ExecutionView
    samples: list[ResourceSampleView]
    highest_cpu_percent: float | None = None
    highest_memory_mib: int | None = None
    peak_basis: str = "sampled"


# --------------------------------------------------------------------------- 注册表（D 批）


def _first_validation_message(exc: Exception) -> str:
    """把嵌套 Pydantic 校验错误收敛成一条可读原因（不暴露内部路径）。"""

    errors = getattr(exc, "errors", None)
    if callable(errors):
        items = errors()
        if items:
            message = items[0].get("msg")
            if message:
                return str(message)
    return str(exc)


class RegistryFormalTaskRequest(V3Model):
    task_id: str = Field(min_length=1, max_length=64)
    mode: FormalMode

    @field_validator("task_id")
    @classmethod
    def _check_task(cls, value: str) -> str:
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError("task_id 必须是 1..64 位小写标识符")
        return value

    def to_ref(self) -> FormalTaskRef:
        return FormalTaskRef(task_id=self.task_id, mode=self.mode)


class RegistryCapabilityRequest(V3Model):
    """一条阶段能力声明；Formal 必须登记 task，mode 由登记固定。"""

    stage: Stage
    native_report: str = Field(min_length=1, max_length=128)
    equivalence_class: str = Field(min_length=1, max_length=64)
    signoff: bool = False
    formal_tasks: list[RegistryFormalTaskRequest] = Field(default_factory=list)

    @field_validator("native_report")
    @classmethod
    def _check_report(cls, value: str) -> str:
        candidate = value.strip()
        if not candidate or candidate.startswith("/") or ".." in candidate:
            raise ValueError("native_report 必须是登记资产内的相对路径")
        return candidate

    @field_validator("equivalence_class")
    @classmethod
    def _check_class(cls, value: str) -> str:
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError("equivalence_class 必须是 1..64 位小写标识符")
        return value

    @field_validator("formal_tasks")
    @classmethod
    def _check_tasks(
        cls, value: list[RegistryFormalTaskRequest]
    ) -> list[RegistryFormalTaskRequest]:
        if len(value) > MAX_FORMAL_TASKS:
            raise ValueError(f"formal_tasks 最多 {MAX_FORMAL_TASKS} 项")
        return value

    def to_capability(self) -> ToolCapability:
        return ToolCapability(
            stage=self.stage,
            native_report=self.native_report,
            equivalence_class=self.equivalence_class,
            signoff=self.signoff,
            formal_tasks=tuple(item.to_ref() for item in self.formal_tasks),
        )


class RegistryParamRequest(V3Model):
    """参数 Schema；值必须能安全进入 argv（不是 shell 片段）。"""

    name: str = Field(min_length=1, max_length=64)
    kind: ParamKind = ParamKind.STRING
    required: bool = False
    choices: list[str] = Field(default_factory=list)
    minimum: int | None = Field(default=None, ge=-1_000_000_000, le=1_000_000_000)
    maximum: int | None = Field(default=None, ge=-1_000_000_000, le=1_000_000_000)
    max_length: int = Field(default=64, ge=1, le=MAX_PARAM_CHARS)

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError("参数名必须是 1..64 位小写标识符")
        return value

    @field_validator("choices")
    @classmethod
    def _check_choices(cls, value: list[str]) -> list[str]:
        if len(value) > MAX_PARAM_CHOICES:
            raise ValueError(f"choices 最多 {MAX_PARAM_CHOICES} 项")
        if len(set(value)) != len(value):
            raise ValueError("choices 不能重复")
        for item in value:
            if not PARAM_VALUE_PATTERN.match(item) or item.startswith("-"):
                raise ValueError("choices 只能包含安全字符且不能以 '-' 开头")
        return value

    def to_param(self) -> ParamSpec:
        return ParamSpec(
            name=self.name,
            kind=self.kind,
            required=self.required,
            choices=tuple(self.choices),
            minimum=self.minimum,
            maximum=self.maximum,
            max_length=self.max_length,
        )


class RegistryRevisionRequest(V3Model):
    """一次 revision 的内容；revision 号由服务端分配，客户端不得自选。"""

    adapter: str = Field(min_length=1, max_length=64)
    parser: str = Field(min_length=1, max_length=64)
    schema_digest: str | None = None
    command_name: str | None = Field(default=None, max_length=32)
    image_digest: str | None = None
    endpoint_ref: str | None = Field(default=None, max_length=512)
    secret_ref: str | None = Field(default=None, max_length=256)
    capabilities: list[RegistryCapabilityRequest] = Field(
        default_factory=list, max_length=MAX_CAPABILITIES
    )
    params: list[RegistryParamRequest] = Field(default_factory=list, max_length=MAX_PARAMS)
    note: str = Field(default="", max_length=1000)

    @field_validator("adapter", "parser")
    @classmethod
    def _check_adapter(cls, value: str) -> str:
        if not ADAPTER_NAME_PATTERN.match(value):
            raise ValueError("adapter/parser 必须是 1..64 位小写标识符")
        return value

    @field_validator("schema_digest", "image_digest")
    @classmethod
    def _check_digest(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not SHA256_PATTERN.match(value):
            raise ValueError("digest 必须是 sha256:<64 hex>")
        return value

    @field_validator("command_name")
    @classmethod
    def _check_command(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not JOB_NAME_PATTERN.match(value):
            raise ValueError("command_name 必须是部署登记的命令名")
        return value

    @model_validator(mode="after")
    def _check_domain(self) -> RegistryRevisionRequest:
        self.to_revision(number=1, created_by="", now=utcnow())
        return self

    def to_revision(
        self, *, number: int, created_by: str, now: datetime
    ) -> RegistryRevision:
        try:
            return RegistryRevision(
                revision=number,
                adapter=self.adapter,
                parser=self.parser,
                schema_digest=self.schema_digest,
                command_name=self.command_name,
                image_digest=self.image_digest,
                endpoint_ref=self.endpoint_ref,
                secret_ref=self.secret_ref,
                capabilities=tuple(item.to_capability() for item in self.capabilities),
                params=tuple(item.to_param() for item in self.params),
                note=self.note,
                created_by=created_by,
                created_at=now,
            )
        except ValueError as exc:
            raise ValueError(_first_validation_message(exc)) from exc


class RegistryEntryCreateRequest(V3Model):
    """首次登记：entry 元数据 + revision 1；revision 号不可由客户端指定。"""

    tenant: str
    project: str | None = None
    entry_id: str
    kind: EntryKind = EntryKind.TOOL
    source_kind: SourceKind
    ecosystem: Ecosystem
    transport: Transport
    display_name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    priority: int = Field(default=100, ge=0, le=1000)
    revision: RegistryRevisionRequest

    @field_validator("tenant")
    @classmethod
    def _check_tenant(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("project")
    @classmethod
    def _check_project(cls, value: str | None) -> str | None:
        return _optional_scope_id(value)

    @field_validator("entry_id")
    @classmethod
    def _check_entry(cls, value: str) -> str:
        if not ENTRY_ID_PATTERN.match(value):
            raise ValueError("entry_id 必须是 1..64 位小写标识符（可含 . _ -）")
        return value

    @field_validator("display_name")
    @classmethod
    def _check_display(cls, value: str) -> str:
        candidate = value.strip()
        if not candidate:
            raise ValueError("display_name 不能为空")
        return candidate

    def scope(self) -> ResourceScope:
        return (
            ResourceScope.tenant_scope(self.tenant)
            if self.project is None
            else ResourceScope.project_scope(self.tenant, self.project)
        )

    def to_entry(self, *, created_by: str, now: datetime) -> RegistryEntry:
        try:
            return RegistryEntry(
                entry_id=self.entry_id,
                kind=self.kind,
                source_kind=self.source_kind,
                ecosystem=self.ecosystem,
                transport=self.transport,
                scope=self.scope(),
                display_name=self.display_name,
                description=self.description,
                priority=self.priority,
                created_by=created_by,
                created_at=now,
                updated_at=now,
            )
        except ValueError as exc:
            raise ValueError(_first_validation_message(exc)) from exc

    @model_validator(mode="after")
    def _check_domain(self) -> RegistryEntryCreateRequest:
        self.to_entry(created_by="", now=utcnow())
        return self


class RegistryRevisionAppendRequest(V3Model):
    tenant: str
    revision: RegistryRevisionRequest

    @field_validator("tenant")
    @classmethod
    def _check_tenant(cls, value: str) -> str:
        return _scope_id(value)


class RegistryStatusRequest(V3Model):
    tenant: str
    status: EntryStatus

    @field_validator("tenant")
    @classmethod
    def _check_tenant(cls, value: str) -> str:
        return _scope_id(value)


class RegistryHealthRequest(V3Model):
    """外部探测器回报的健康结论；平台自身不执行探测。"""

    tenant: str
    entry_id: str
    revision: int = Field(ge=1, le=10_000)
    state: HealthState
    detail: str = Field(default="", max_length=500)
    source: str = Field(default="external_probe", max_length=64)
    ttl_s: int = Field(default=HEALTH_TTL_S, ge=1, le=HEALTH_TTL_MAX_S)

    @field_validator("tenant")
    @classmethod
    def _check_tenant(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("entry_id")
    @classmethod
    def _check_entry(cls, value: str) -> str:
        if not ENTRY_ID_PATTERN.match(value):
            raise ValueError("entry_id 非法")
        return value

    @field_validator("source")
    @classmethod
    def _check_source(cls, value: str) -> str:
        if not HEALTH_SOURCE_PATTERN.match(value):
            raise ValueError("source 必须是简单标识（不得含空格或控制字符）")
        return value


class RegistrySeedRequest(V3Model):
    tenant: str
    project: str | None = None

    @field_validator("tenant")
    @classmethod
    def _check_tenant(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("project")
    @classmethod
    def _check_project(cls, value: str | None) -> str | None:
        return _optional_scope_id(value)


class _RouteFields(V3Model):
    """路由请求的公共字段；Formal 的 task/mode 约束在此与领域模型同步。"""

    stage: Stage
    requested_entry_id: str | None = None
    params: dict[str, str] = Field(default_factory=dict)
    allow_fallback: bool = False
    allow_unverified_open_source: bool = False
    require_signoff: bool = False
    formal_task_id: str | None = None
    formal_mode: FormalMode | None = None

    @field_validator("requested_entry_id")
    @classmethod
    def _check_requested(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not ENTRY_ID_PATTERN.match(value):
            raise ValueError("requested_entry_id 非法")
        return value

    @field_validator("formal_task_id")
    @classmethod
    def _check_task(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError("formal_task_id 非法")
        return value

    @field_validator("params")
    @classmethod
    def _check_params(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > MAX_PARAMS:
            raise ValueError(f"params 最多 {MAX_PARAMS} 项")
        for key, item in value.items():
            if not IDENTIFIER_PATTERN.match(key):
                raise ValueError(f"参数名非法：{key}")
            if not isinstance(item, str) or len(item) > MAX_PARAM_CHARS:
                raise ValueError(f"参数值必须是 <= {MAX_PARAM_CHARS} 字符的字符串")
            if any(ord(char) < 0x20 for char in item):
                raise ValueError("参数值不得包含控制字符")
        return value

    @model_validator(mode="after")
    def _check_formal(self) -> _RouteFields:
        if self.stage is Stage.FORMAL and not self.formal_task_id:
            raise ValueError("Formal 必须提交已登记的 task ID")
        if self.stage is not Stage.FORMAL and (
            self.formal_task_id is not None or self.formal_mode is not None
        ):
            raise ValueError("只有 formal 阶段可以携带 formal_task_id/formal_mode")
        if self.stage is Stage.FORMAL and self.allow_fallback:
            raise ValueError("Formal 不允许回退")
        return self

    def to_route_request(self, scope: ResourceScope) -> RouteRequest:
        try:
            return RouteRequest(
                scope=scope,
                stage=self.stage,
                requested_entry_id=self.requested_entry_id,
                params=dict(self.params),
                allow_fallback=self.allow_fallback,
                allow_unverified_open_source=self.allow_unverified_open_source,
                require_signoff=self.require_signoff,
                formal_task_id=self.formal_task_id,
                formal_mode=self.formal_mode,
            )
        except ValueError as exc:
            raise ValueError(_first_validation_message(exc)) from exc


class ToolRouteRequest(_RouteFields):
    """候选查询：作用域由服务端解析，工作区必须带 project。"""

    tenant: str
    project: str | None = None
    workspace: str | None = None

    @field_validator("tenant")
    @classmethod
    def _check_tenant(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("project", "workspace")
    @classmethod
    def _check_optional_ids(cls, value: str | None) -> str | None:
        return _optional_scope_id(value)

    @model_validator(mode="after")
    def _check_space(self) -> ToolRouteRequest:
        if self.workspace is not None and self.project is None:
            raise ValueError("提供 workspace 时必须同时提供 project")
        return self


class ToolBindingRequest(_RouteFields):
    """运行绑定：作用域与 run_id 由路径决定，不接受 body 里的作用域。"""


class RegistryFormalTaskView(V3Model):
    task_id: str
    mode: FormalMode


class RegistryCapabilityView(V3Model):
    stage: Stage
    native_report: str
    equivalence_class: str
    signoff: bool
    formal_tasks: list[RegistryFormalTaskView]

    @classmethod
    def from_capability(cls, item: ToolCapability) -> RegistryCapabilityView:
        return cls(
            stage=item.stage,
            native_report=item.native_report,
            equivalence_class=item.equivalence_class,
            signoff=item.signoff,
            formal_tasks=[
                RegistryFormalTaskView(task_id=task.task_id, mode=task.mode)
                for task in item.formal_tasks
            ],
        )


class RegistryParamView(V3Model):
    name: str
    kind: ParamKind
    required: bool
    choices: list[str]
    minimum: int | None = None
    maximum: int | None = None
    max_length: int

    @classmethod
    def from_param(cls, item: ParamSpec) -> RegistryParamView:
        return cls(
            name=item.name,
            kind=item.kind,
            required=item.required,
            choices=list(item.choices),
            minimum=item.minimum,
            maximum=item.maximum,
            max_length=item.max_length,
        )


class RegistryRevisionView(V3Model):
    revision: int
    adapter: str
    parser: str
    adapter_approved: bool
    schema_digest: str | None = None
    command_name: str | None = None
    image_digest: str | None = None
    endpoint_ref: str | None = None
    has_secret: bool = False
    capabilities: list[RegistryCapabilityView]
    params: list[RegistryParamView]
    note: str = ""
    created_by: str = ""
    created_at: datetime

    @classmethod
    def from_revision(cls, item: RegistryRevision) -> RegistryRevisionView:
        return cls(
            revision=item.revision,
            adapter=item.adapter,
            parser=item.parser,
            adapter_approved=item.adapter_approved,
            schema_digest=item.schema_digest,
            command_name=item.command_name,
            image_digest=item.image_digest,
            endpoint_ref=item.endpoint_ref,
            has_secret=bool(item.secret_ref),
            capabilities=[
                RegistryCapabilityView.from_capability(cap) for cap in item.capabilities
            ],
            params=[RegistryParamView.from_param(param) for param in item.params],
            note=item.note,
            created_by=item.created_by,
            created_at=item.created_at,
        )


class RegistryHealthView(V3Model):
    """健康只描述外部探测结论；``effective_state`` 已按 TTL 回落。"""

    state: HealthState
    effective_state: HealthState
    detail: str = ""
    source: str = ""
    checked_at: datetime
    expires_at: datetime
    expired: bool = False

    @classmethod
    def from_record(cls, item: HealthRecord, *, now: datetime | None = None) -> RegistryHealthView:
        moment = now or utcnow()
        return cls(
            state=item.state,
            effective_state=item.state_at(moment),
            detail=item.detail,
            source=item.source,
            checked_at=item.checked_at,
            expires_at=item.expires_at,
            expired=item.expired(moment),
        )


class RegistryEntryView(V3Model):
    entry_id: str
    kind: EntryKind
    source_kind: SourceKind
    ecosystem: Ecosystem
    transport: Transport
    tenant: str
    project: str | None = None
    display_name: str
    description: str = ""
    priority: int
    status: EntryStatus
    current_revision: int
    revision: RegistryRevisionView
    health: RegistryHealthView
    created_by: str = ""
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_candidate(
        cls, item: RegistryCandidate, *, now: datetime | None = None
    ) -> RegistryEntryView:
        entry = item.entry
        return cls(
            entry_id=entry.entry_id,
            kind=entry.kind,
            source_kind=entry.source_kind,
            ecosystem=entry.ecosystem,
            transport=entry.transport,
            tenant=entry.tenant,
            project=entry.project,
            display_name=entry.display_name,
            description=entry.description,
            priority=entry.priority,
            status=entry.status,
            current_revision=entry.current_revision,
            revision=RegistryRevisionView.from_revision(item.revision),
            health=RegistryHealthView.from_record(item.health, now=now),
            created_by=entry.created_by,
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )


class RegistryEntryListV3(V3Model):
    items: list[RegistryEntryView]
    total: int


class RegistrySeedResultV3(V3Model):
    items: list[RegistryEntryView]
    total: int


class ToolSelectionView(V3Model):
    entry_id: str
    revision: int
    health: HealthState
    signoff: bool
    native_report: str
    equivalence_class: str
    entry_kind: EntryKind
    source_kind: SourceKind
    ecosystem: Ecosystem
    adapter: str
    parser: str
    formal_task_id: str | None = None
    formal_mode: FormalMode | None = None


class RejectionView(V3Model):
    entry_id: str
    revision: int
    reason: str
    detail: str = ""


class RouteDecisionView(V3Model):
    """路由结论：selected 与 rejections 一并返回，前端不得只显示结果。"""

    stage: Stage
    requested_entry_id: str | None = None
    selected: ToolSelectionView | None = None
    fallback: bool = False
    fallback_reason: str = ""
    strict: bool = False
    params: dict[str, str] = Field(default_factory=dict)
    rejections: list[RejectionView] = Field(default_factory=list)
    formal_task_id: str | None = None
    formal_mode: FormalMode | None = None
    blocked: bool = False
    decided_at: datetime

    @classmethod
    def from_decision(cls, item: RouteDecision) -> RouteDecisionView:
        selected = item.selected
        return cls(
            stage=item.stage,
            requested_entry_id=item.requested_entry_id,
            selected=(
                None
                if selected is None
                else ToolSelectionView(
                    entry_id=selected.entry_id,
                    revision=selected.revision,
                    health=selected.health,
                    signoff=selected.signoff,
                    native_report=selected.native_report,
                    equivalence_class=selected.equivalence_class,
                    entry_kind=selected.entry_kind,
                    source_kind=selected.source_kind,
                    ecosystem=selected.ecosystem,
                    adapter=selected.adapter,
                    parser=selected.parser,
                    formal_task_id=selected.formal_task_id,
                    formal_mode=selected.formal_mode,
                )
            ),
            fallback=item.fallback,
            fallback_reason=item.fallback_reason,
            strict=item.strict,
            params=dict(item.params),
            rejections=[
                RejectionView(
                    entry_id=rejection.entry_id,
                    revision=rejection.revision,
                    reason=rejection.reason.value,
                    detail=rejection.detail,
                )
                for rejection in item.rejections
            ],
            formal_task_id=item.formal_task_id,
            formal_mode=item.formal_mode,
            blocked=item.blocked,
            decided_at=item.decided_at,
        )


class ToolBindingView(V3Model):
    binding_id: str
    tenant: str
    project: str
    workspace: str
    owner: str
    run_id: str
    stage: Stage
    requested_entry_id: str | None = None
    requested_revision: int | None = None
    entry_id: str
    revision: int
    fallback: bool = False
    fallback_reason: str = ""
    params: dict[str, str] = Field(default_factory=dict)
    evidence_checksum: str | None = None
    created_by: str = ""
    created_at: datetime
    invalidated_at: datetime | None = None
    invalid_reason: str = ""
    active: bool = True

    @classmethod
    def from_binding(cls, item: ToolBinding) -> ToolBindingView:
        return cls(
            binding_id=item.binding_id,
            tenant=item.scope.tenant,
            project=item.scope.project or "",
            workspace=item.scope.workspace or "",
            owner=item.scope.owner or "",
            run_id=item.run_id,
            stage=item.stage,
            requested_entry_id=item.requested_entry_id,
            requested_revision=item.requested_revision,
            entry_id=item.entry_id,
            revision=item.revision,
            fallback=item.fallback,
            fallback_reason=item.fallback_reason,
            params=dict(item.params),
            evidence_checksum=item.evidence_checksum,
            created_by=item.created_by,
            created_at=item.created_at,
            invalidated_at=item.invalidated_at,
            invalid_reason=item.invalid_reason,
            active=item.active,
        )


class ToolBindingListV3(V3Model):
    items: list[ToolBindingView]
    total: int


class ToolBindingCreatedV3(V3Model):
    """绑定结果连同当时的完整路由结论一起返回，便于展示 requested/actual。"""

    binding: ToolBindingView
    decision: RouteDecisionView


class ToolEvidenceRequest(V3Model):
    checksum: str

    @field_validator("checksum")
    @classmethod
    def _check_checksum(cls, value: str) -> str:
        if not SHA256_PATTERN.match(value):
            raise ValueError("checksum 必须是 sha256:<64 hex>")
        return value


class ToolBindingInvalidateRequest(V3Model):
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, value: str) -> str:
        candidate = value.strip()
        if not candidate:
            raise ValueError("失效必须给出原因")
        return candidate


# --------------------------------------------------------------------------- 协议端点


class _SharedProtocolScope(V3Model):
    """端点/插件/发布只能挂在团队级或项目级：个人工作区不接外部连接。"""

    tenant: str
    project: str | None = None

    @field_validator("tenant")
    @classmethod
    def _check_tenant(cls, value: str) -> str:
        return _scope_id(value)

    @field_validator("project")
    @classmethod
    def _check_project(cls, value: str | None) -> str | None:
        return _optional_scope_id(value)

    def scope(self) -> ResourceScope:
        if self.project is None:
            return ResourceScope.tenant_scope(self.tenant)
        return ResourceScope.project_scope(self.tenant, self.project)


class EndpointTargetRequest(V3Model):
    """审批目标的输入形态；规范化与拒绝规则仍在领域模型里。"""

    scheme: str = Field(default="https", max_length=8)
    host: str = Field(min_length=1, max_length=253)
    port: int | None = Field(default=None, ge=1, le=65535)
    path: str = Field(default="", max_length=512)

    def to_target(self) -> EndpointTarget:
        return EndpointTarget(
            scheme=self.scheme, host=self.host, port=self.port, path=self.path
        )

    @model_validator(mode="after")
    def _check_target(self) -> EndpointTargetRequest:
        try:
            self.to_target()
        except ValueError as exc:
            raise ValueError(_first_validation_message(exc)) from exc
        return self


class EndpointCreateRequest(_SharedProtocolScope):
    """登记 draft 端点：客户端不能直接登记为 approved。"""

    endpoint_id: str
    protocol: ProtocolKind = ProtocolKind.HTTP
    target: EndpointTargetRequest
    host_allowlist: list[str] = Field(default_factory=list, max_length=MAX_ALLOWED_HOSTS)
    allow_private: bool = False
    private_reason: str = Field(default="", max_length=500)
    allow_plain_http: bool = False
    max_redirects: int = Field(default=0, ge=0, le=MAX_REDIRECTS)
    note: str = Field(default="", max_length=1000)

    @field_validator("endpoint_id")
    @classmethod
    def _check_endpoint(cls, value: str) -> str:
        if not ENDPOINT_ID_PATTERN.match(value):
            raise ValueError("endpoint_id 必须是 1..64 位小写标识符（可含 . _ -）")
        return value

    def to_approval(self, *, actor: str, now: datetime) -> EndpointApproval:
        return EndpointApproval(
            endpoint_id=self.endpoint_id,
            protocol=self.protocol,
            scope=self.scope(),
            target=self.target.to_target(),
            host_allowlist=tuple(self.host_allowlist),
            allow_private=self.allow_private,
            private_reason=self.private_reason.strip(),
            allow_plain_http=self.allow_plain_http,
            max_redirects=self.max_redirects,
            state=EndpointState.DRAFT,
            requested_by=actor,
            note=self.note,
            created_at=now,
            updated_at=now,
        )

    @model_validator(mode="after")
    def _check_domain(self) -> EndpointCreateRequest:
        try:
            self.to_approval(actor="", now=utcnow())
        except ValueError as exc:
            raise ValueError(_first_validation_message(exc)) from exc
        return self


class EndpointDecisionRequest(_SharedProtocolScope):
    """审批动作：只允许批准或撤销，草稿由登记产生。"""

    state: EndpointState
    expires_at: datetime | None = None
    note: str = Field(default="", max_length=1000)

    @field_validator("state")
    @classmethod
    def _check_state(cls, value: EndpointState) -> EndpointState:
        if value is EndpointState.DRAFT:
            raise ValueError("审批接口只能批准或撤销端点")
        return value

    @field_validator("expires_at")
    @classmethod
    def _check_expiry(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("expires_at 必须带时区")
        return value.astimezone(UTC)


class EndpointCheckRequest(_SharedProtocolScope):
    """连接前校验：看本次重定向与实际连接 IP，不修改审批。"""

    redirect_count: int = Field(default=0, ge=0, le=MAX_REDIRECTS)
    connected_ip: str | None = Field(default=None, max_length=64)
    pinned_ips: list[str] = Field(default_factory=list, max_length=MAX_ALLOWED_HOSTS)


class EndpointTargetView(V3Model):
    scheme: str
    host: str
    port: int
    path: str
    uri: str

    @classmethod
    def from_target(cls, item: EndpointTarget) -> EndpointTargetView:
        return cls(
            scheme=item.scheme,
            host=item.host,
            port=item.effective_port,
            path=item.path,
            uri=item.uri,
        )


class EndpointView(V3Model):
    """审批视图：不回传 private_reason（可能描述内网拓扑）。"""

    endpoint_id: str
    protocol: ProtocolKind
    tenant: str
    project: str | None = None
    target: EndpointTargetView
    host_allowlist: list[str] = Field(default_factory=list)
    allow_private: bool = False
    allow_plain_http: bool = False
    max_redirects: int = 0
    state: EndpointState
    active: bool = False
    requested_by: str = ""
    approved_by: str = ""
    approved_at: datetime | None = None
    expires_at: datetime | None = None
    note: str = ""
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_approval(
        cls, item: EndpointApproval, *, now: datetime | None = None
    ) -> EndpointView:
        return cls(
            endpoint_id=item.endpoint_id,
            protocol=item.protocol,
            tenant=item.scope.tenant,
            project=item.scope.project,
            target=EndpointTargetView.from_target(item.target),
            host_allowlist=list(item.host_allowlist),
            allow_private=item.allow_private,
            allow_plain_http=item.allow_plain_http,
            max_redirects=item.max_redirects,
            state=item.state,
            active=item.active(now=now),
            requested_by=item.requested_by,
            approved_by=item.approved_by,
            approved_at=item.approved_at,
            expires_at=item.expires_at,
            note=item.note,
            created_at=item.created_at,
            updated_at=item.updated_at,
        )


class EndpointListV3(V3Model):
    items: list[EndpointView]
    total: int


class EndpointCheckView(V3Model):
    """校验结论：allowed 与 denial 一并返回，前端不得只显示结果。"""

    allowed: bool
    denial: str | None = None
    target_uri: str = ""
    resolved_ips: list[str] = Field(default_factory=list)
    host_class: str | None = None
    detail: str = ""

    @classmethod
    def from_decision(cls, item: EndpointDecision) -> EndpointCheckView:
        return cls(
            allowed=item.allowed,
            denial=None if item.denial is None else item.denial.value,
            target_uri=item.target_uri,
            resolved_ips=list(item.resolved_ips),
            host_class=None if item.host_class is None else item.host_class.value,
            detail=item.detail,
        )


class SchemaValidateRequest(V3Model):
    """外部 MCP/工具 Schema 原文；平台只做预算校验，不解析远程引用。"""

    schema_text: str = Field(min_length=2, max_length=MAX_SCHEMA_BYTES)


class SchemaBudgetView(V3Model):
    ok: bool
    size_bytes: int
    max_depth: int
    nodes: int
    problems: list[str] = Field(default_factory=list)

    @classmethod
    def from_result(cls, item: SchemaBudgetResult) -> SchemaBudgetView:
        return cls(
            ok=item.ok,
            size_bytes=item.size_bytes,
            max_depth=item.max_depth,
            nodes=item.nodes,
            problems=[problem.value for problem in item.problems],
        )


# --------------------------------------------------------------------------- 插件


class PluginManifestRequest(_SharedProtocolScope):
    """插件声明：没有源码字段，审核状态由审批动作产生。"""

    plugin_id: str
    version: str
    kind: EntryKind = EntryKind.TOOL
    adapter: str = Field(min_length=1, max_length=64)
    parser: str = Field(min_length=1, max_length=64)
    schema_digest: str | None = None
    image_digest: str
    capabilities: list[RegistryCapabilityRequest] = Field(
        min_length=1, max_length=MAX_CAPABILITIES
    )
    command_names: list[str] = Field(
        default_factory=list, max_length=MAX_MANIFEST_COMMANDS
    )
    profiles: list[str] = Field(default_factory=list, max_length=MAX_MANIFEST_PROFILES)
    source_license: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=1000)

    @field_validator("adapter", "parser")
    @classmethod
    def _check_adapter(cls, value: str) -> str:
        if not ADAPTER_NAME_PATTERN.match(value):
            raise ValueError("adapter/parser 必须是 1..64 位小写标识符")
        return value

    @field_validator("schema_digest")
    @classmethod
    def _check_schema_digest(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not SHA256_PATTERN.match(value):
            raise ValueError("schema_digest 必须是 sha256:<64 hex>")
        return value

    @field_validator("source_license")
    @classmethod
    def _check_license(cls, value: str) -> str:
        candidate = value.strip()
        if not candidate:
            raise ValueError("source_license 不能为空")
        return candidate

    def to_manifest(self, *, actor: str, now: datetime) -> PluginManifest:
        return PluginManifest(
            plugin_id=self.plugin_id,
            version=self.version,
            kind=self.kind,
            adapter=self.adapter,
            parser=self.parser,
            schema_digest=self.schema_digest,
            image_digest=self.image_digest,
            capabilities=tuple(item.to_capability() for item in self.capabilities),
            command_names=tuple(self.command_names),
            profiles=tuple(self.profiles),
            source_license=self.source_license,
            status=PluginStatus.DRAFT,
            submitted_by=actor,
            submitted_at=now,
            note=self.note,
        )

    @model_validator(mode="after")
    def _check_domain(self) -> PluginManifestRequest:
        try:
            self.to_manifest(actor="", now=utcnow())
        except ValueError as exc:
            raise ValueError(_first_validation_message(exc)) from exc
        return self


class PluginDecisionRequest(_SharedProtocolScope):
    """审核动作；reviewed_build 只对 approve 有意义，且必须显式为真。"""

    action: str
    reviewed_build: bool = False
    note: str = Field(default="", max_length=1000)

    @field_validator("action")
    @classmethod
    def _check_action(cls, value: str) -> str:
        candidate = value.strip().lower()
        if candidate not in {"approve", "reject", "revoke"}:
            raise ValueError("action 只能是 approve/reject/revoke")
        return candidate


class PluginView(V3Model):
    plugin_id: str
    version: str
    kind: EntryKind
    adapter: str
    parser: str
    schema_digest: str | None = None
    image_digest: str
    capabilities: list[RegistryCapabilityView] = Field(default_factory=list)
    command_names: list[str] = Field(default_factory=list)
    profiles: list[str] = Field(default_factory=list)
    source_license: str
    status: PluginStatus
    reviewed_build: bool = False
    routable: bool = False
    submitted_by: str = ""
    submitted_at: datetime
    decided_by: str = ""
    decided_at: datetime | None = None
    note: str = ""

    @classmethod
    def from_manifest(cls, item: PluginManifest) -> PluginView:
        return cls(
            plugin_id=item.plugin_id,
            version=item.version,
            kind=item.kind,
            adapter=item.adapter,
            parser=item.parser,
            schema_digest=item.schema_digest,
            image_digest=item.image_digest,
            capabilities=[
                RegistryCapabilityView.from_capability(cap)
                for cap in item.capabilities
            ],
            command_names=list(item.command_names),
            profiles=list(item.profiles),
            source_license=item.source_license,
            status=item.status,
            reviewed_build=item.reviewed_build,
            routable=item.routable,
            submitted_by=item.submitted_by,
            submitted_at=item.submitted_at,
            decided_by=item.decided_by,
            decided_at=item.decided_at,
            note=item.note,
        )


class PluginListV3(V3Model):
    items: list[PluginView]
    total: int


# --------------------------------------------------------------------------- 私有发布


class ComponentReleaseRequest(_SharedProtocolScope):
    """登记发布：release_id 由服务端生成，镜像/Profile/许可由服务端核对。"""

    plugin_id: str
    version: str
    kind: ReleaseKind
    image_digest: str | None = None
    artifact_checksum: str | None = None
    profiles: list[str] = Field(default_factory=list, max_length=MAX_MANIFEST_PROFILES)
    source_license: str | None = Field(default=None, max_length=200)
    note: str = Field(default="", max_length=1000)

    @field_validator("image_digest", "artifact_checksum")
    @classmethod
    def _check_digest(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not SHA256_PATTERN.match(value):
            raise ValueError("digest/checksum 必须是 sha256:<64 hex>")
        return value

    @model_validator(mode="after")
    def _check_domain(self) -> ComponentReleaseRequest:
        try:
            ComponentRelease(
                release_id="0" * 32,
                plugin_id=self.plugin_id,
                version=self.version,
                kind=self.kind,
                image_digest=self.image_digest,
                artifact_checksum=self.artifact_checksum,
                profiles=tuple(self.profiles),
                source_license=self.source_license or "unknown",
                note=self.note,
            )
        except ValueError as exc:
            raise ValueError(_first_validation_message(exc)) from exc
        return self


class ComponentReleaseView(V3Model):
    release_id: str
    plugin_id: str
    version: str
    kind: ReleaseKind
    image_digest: str | None = None
    artifact_checksum: str | None = None
    profiles: list[str] = Field(default_factory=list)
    source_license: str
    approved: bool = False
    approved_by: str = ""
    approved_at: datetime | None = None
    created_by: str = ""
    created_at: datetime
    note: str = ""

    @classmethod
    def from_release(cls, item: ComponentRelease) -> ComponentReleaseView:
        return cls(
            release_id=item.release_id,
            plugin_id=item.plugin_id,
            version=item.version,
            kind=item.kind,
            image_digest=item.image_digest,
            artifact_checksum=item.artifact_checksum,
            profiles=list(item.profiles),
            source_license=item.source_license,
            approved=item.approved,
            approved_by=item.approved_by,
            approved_at=item.approved_at,
            created_by=item.created_by,
            created_at=item.created_at,
            note=item.note,
        )


class ComponentReleaseListV3(V3Model):
    items: list[ComponentReleaseView]
    total: int


class ReleaseApproveRequest(_SharedProtocolScope):
    """批准请求只带作用域；批准人取自认证身份。"""


# --------------------------------------------------------------------------- Canvas


class _CanvasIdentity(V3Model):
    """客户端持有的执行图身份；任何漂移都由服务端按 409 拒绝。"""

    graph_revision: str = Field(min_length=71, max_length=71)
    bundle_digest: str | None = Field(default=None, max_length=80)

    @field_validator("graph_revision")
    @classmethod
    def _check_revision(cls, value: str) -> str:
        if not GRAPH_REVISION_PATTERN.match(value):
            raise ValueError("graph_revision 必须是 sha256:<64 hex>")
        return value

    @field_validator("bundle_digest")
    @classmethod
    def _check_bundle(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return normalize_checksum(value)
        except ValueError as exc:
            raise ValueError("bundle_digest 必须是 sha256 摘要") from exc


class CanvasPatchChangeRequest(V3Model):
    """单个文件的受限 patch；路径/版本/checksum 必须与锚点一致。"""

    path: str = Field(min_length=1, max_length=240)
    base_version: int = Field(ge=1)
    base_checksum: str = Field(min_length=1, max_length=80)
    diff: str = Field(min_length=8, max_length=MAX_DIFF_CHARS)

    def to_change(self) -> PatchChange:
        return PatchChange(
            path=self.path,
            base_version=self.base_version,
            base_checksum=self.base_checksum,
            diff=self.diff,
        )

    @field_validator("base_checksum")
    @classmethod
    def _check_checksum(cls, value: str) -> str:
        try:
            return normalize_checksum(value)
        except ValueError as exc:
            raise ValueError("base_checksum 必须是 sha256 摘要") from exc

    @model_validator(mode="after")
    def _check_domain(self) -> CanvasPatchChangeRequest:
        try:
            self.to_change()
        except ValueError as exc:
            raise ValueError(_first_validation_message(exc)) from exc
        return self


class CanvasProposalRequest(_CanvasIdentity):
    """局部改进请求；文件归属与证据一律由服务端重建锚点后校验。"""

    node_id: str = Field(min_length=3, max_length=96)
    instruction: str = Field(min_length=MIN_INSTRUCTION_CHARS, max_length=MAX_INSTRUCTION_BYTES)
    changes: list[CanvasPatchChangeRequest] = Field(
        min_length=1, max_length=MAX_PATCH_FILES
    )
    cross_file: bool = False

    @field_validator("node_id")
    @classmethod
    def _check_node(cls, value: str) -> str:
        if not NODE_ID_PATTERN.match(value):
            raise ValueError("node_id 必须是 <stage>.<attempt>")
        return value

    def to_changes(self) -> tuple[PatchChange, ...]:
        return tuple(item.to_change() for item in self.changes)


class CanvasConfirmRequest(_CanvasIdentity):
    """确认提案前必须回传当前 graph/bundle 身份。"""


class CanvasRerunRequest(V3Model):
    """节点入口映射请求；只计划，不启动执行。"""

    node_id: str = Field(min_length=3, max_length=96)
    requested_entry: Literal["spec", "design", "verify", "eda"] | None = None
    tool_changed: bool = False
    resources_changed: bool = False

    @field_validator("node_id")
    @classmethod
    def _check_node(cls, value: str) -> str:
        if not NODE_ID_PATTERN.match(value):
            raise ValueError("node_id 必须是 <stage>.<attempt>")
        return value


class CanvasProposalSummary(V3Model):
    """提案列表项：只含身份与状态，不含 Diff 正文。"""

    proposal_id: str
    base_run_id: str
    node_id: str
    stage: str
    attempt: int
    graph_revision: str
    bundle_digest: str | None = None
    instruction_checksum: str
    patch_checksum: str
    status: str
    patch_uri: str
    created_by: str = ""
    created_at: datetime
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None

    @classmethod
    def from_record(cls, record: CanvasProposalRecord) -> CanvasProposalSummary:
        return cls(
            proposal_id=record.proposal_id,
            base_run_id=record.base_run_id,
            node_id=record.node_id,
            stage=record.stage,
            attempt=record.node_attempt,
            graph_revision=record.graph_revision,
            bundle_digest=record.bundle_digest,
            instruction_checksum=record.instruction_checksum,
            patch_checksum=record.patch_checksum,
            status=record.status,
            patch_uri=record.patch_ref.uri,
            created_by=record.created_by,
            created_at=record.created_at,
            confirmed_by=record.confirmed_by,
            confirmed_at=record.confirmed_at,
        )


class CanvasPatchChangeView(V3Model):
    path: str
    base_version: int
    base_checksum: str
    diff: str


class CanvasProposalDetailView(CanvasProposalSummary):
    """提案详情：逐文件 Diff 供确认；确认后仍保留同一份归档。"""

    instruction: str
    changes: list[CanvasPatchChangeView] = Field(default_factory=list)
    cross_file: bool = False
    cross_file_paths: list[str] = Field(default_factory=list)
    approval_required: bool = True
    executable: bool = True
    checksum: str
    notes: list[str] = Field(default_factory=list)

    @classmethod
    def from_proposal(
        cls, record: CanvasProposalRecord, proposal: PatchProposal
    ) -> CanvasProposalDetailView:
        summary = CanvasProposalSummary.from_record(record).model_dump()
        return cls(
            **summary,
            instruction=proposal.instruction,
            changes=[
                CanvasPatchChangeView(
                    path=change.path,
                    base_version=change.base_version,
                    base_checksum=change.base_checksum,
                    diff=change.diff,
                )
                for change in proposal.changes
            ],
            cross_file=proposal.cross_file,
            cross_file_paths=list(proposal.cross_file_paths),
            approval_required=proposal.approval_required,
            executable=proposal.executable,
            checksum=proposal.checksum,
            notes=list(proposal.notes),
        )


class CanvasProposalListV3(V3Model):
    items: list[CanvasProposalSummary]
    total: int


class CanvasPlanView(V3Model):
    """重跑/回退计划：本接口不启动执行，客户端需显式提交新的 run。"""

    plan: RerunPlan
    execution_started: Literal[False] = False
    note: str = ""


class CanvasConfirmView(CanvasPlanView):
    """确认结果：只归档计划与复现 manifest，不假装已执行。"""

    proposal_id: str
    status: str
    manifest: ReproductionManifest


# --------------------------------------------------------------------------- 设置


class SettingSpecView(V3Model):
    """设置项登记信息：界面据此渲染分区、类型与边界；不含任何取值。"""

    key: str
    section: Literal["connection", "llm", "backend", "resources", "tokens", "identity"]
    title: str
    description: str
    scope: Literal["personal", "tenant"]
    kind: Literal["text", "bool", "int"]
    secret: bool = False
    choices: list[str] = Field(default_factory=list)
    min_value: int | None = None
    max_value: int | None = None
    max_length: int = 512


class SettingView(V3Model):
    """一项设置的当前值；敏感项 ``value`` 恒为 null，只有末四位 ``hint``。"""

    key: str
    section: Literal["connection", "llm", "backend", "resources", "tokens", "identity"]
    is_secret: bool
    value: str | int | bool | None = None
    hint: str = ""
    revision: int
    updated_at: datetime
    updated_by: str = ""

    @classmethod
    def from_record(cls, record: SettingRecord) -> SettingView:
        return cls(
            key=record.key,
            section=record.section.value,
            is_secret=record.is_secret,
            value=None if record.is_secret else record.value,
            hint=record.hint,
            revision=record.revision,
            updated_at=record.updated_at,
            updated_by=record.updated_by,
        )


class SettingsListV3(V3Model):
    """一次设置页加载：当前已设置的值 + 该作用域可写的目录项。"""

    tenant: str
    scope: Literal["personal", "tenant"]
    writable: bool = Field(description="鉴权关闭时为 false：设置页只读")
    items: list[SettingView]
    catalog: list[SettingSpecView]
    total: int


class SettingWriteRequest(V3Model):
    """写入一项设置；类型由目录声明的 ``kind`` 决定，不接受嵌套对象。"""

    value: str | int | bool


class ProviderView(V3Model):
    """一条模型提供方的安全投影：密钥只有末四位，任何字段都不含明文。"""

    provider_id: str
    display_name: str = ""
    base_url: str
    model: str
    api_key_hint: str = ""
    target_id: str | None = None
    protocol: str | None = None
    verified_at: datetime | None = None
    enabled: bool
    is_default: bool
    revision: int
    updated_at: datetime
    updated_by: str = ""

    @classmethod
    def from_record(cls, record: ProviderRecord) -> ProviderView:
        return cls(
            provider_id=record.provider_id,
            display_name=record.display_name,
            base_url=record.base_url,
            model=record.model,
            api_key_hint=record.hint,
            target_id=record.target_id,
            protocol=record.protocol,
            verified_at=record.verified_at,
            enabled=record.enabled,
            is_default=record.is_default,
            revision=record.revision,
            updated_at=record.updated_at,
            updated_by=record.updated_by,
        )


class ProviderListV3(V3Model):
    """租户下的模型提供方清单；``writable`` 与设置页同口径（鉴权关闭时只读）。"""

    tenant: str
    writable: bool = Field(description="鉴权关闭时为 false：提供方管理只读")
    items: list[ProviderView]
    total: int
    managed: bool = False
    targets: list[dict] = Field(default_factory=list)


class ProviderWriteRequest(V3Model):
    """新增或覆盖一条提供方；``api_key`` 省略表示沿用已存的密文。

    长度上限与 :mod:`app.settings.providers` 的常量一致（存储层再校验一次）。
    """

    base_url: str | None = Field(default=None, min_length=1, max_length=2048)
    target_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")
    expected_revision: int | None = Field(default=None, ge=0)
    model: str = Field(min_length=1, max_length=200)
    api_key: SecretStr | None = Field(default=None, max_length=512)
    display_name: str | None = Field(default=None, max_length=120)
    enabled: bool | None = None
    make_default: bool = False


# ---------------------------------------------------------------- Verification Task / Plan


class VerificationTaskCreateRequest(V3Model):
    """Task 是长期上下文；可选 initial_plan 与 Task 在同一事务创建。"""

    task_key: str = Field(pattern=TASK_KEY_RE.pattern, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    initial_plan: VerificationPlanBody | None = None
    initial_message: str = Field(default="", max_length=500)


class VerificationTaskUpdateRequest(V3Model):
    """名称、描述和归档状态；version 只从 If-Match 读取。"""

    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    status: VerificationTaskStatus


class VerificationPlanCreateRequest(V3Model):
    """Plan 正文固定为受管工作流批准配置；message 不参与内容幂等。"""

    profile: Name
    profile_version: StrictInt = Field(ge=1, le=2**31 - 1)
    resources: ResourceRequest
    top_module: VerilogName | None = None
    accept_clamp: StrictBool = False
    message: str = Field(default="", max_length=500)

    def body(self) -> VerificationPlanBody:
        return VerificationPlanBody(
            profile=self.profile, profile_version=self.profile_version, resources=self.resources,
            top_module=self.top_module, accept_clamp=self.accept_clamp,
        )


class VerificationPlanVersionView(V3Model):
    plan_version_id: StableId
    task_id: StableId
    version: int
    profile: Name
    profile_version: int
    resources: ResourceRequest
    top_module: VerilogName | None = None
    accept_clamp: bool
    checksum: str
    message: str = ""
    created_by: str
    created_at: datetime

    @classmethod
    def from_record(cls, record: VerificationPlanVersionRecord) -> VerificationPlanVersionView:
        return cls(
            plan_version_id=record.plan_version_id, task_id=record.task_id, version=record.version,
            profile=record.body.profile, profile_version=record.body.profile_version,
            resources=record.body.resources, top_module=record.body.top_module,
            accept_clamp=record.body.accept_clamp, checksum=record.checksum, message=record.message,
            created_by=record.created_by, created_at=record.created_at,
        )


class VerificationPlanCreatedView(V3Model):
    plan: VerificationPlanVersionView
    created: bool


class VerificationPlanListV3(V3Model):
    items: list[VerificationPlanVersionView]
    total: int


class VerificationTaskView(V3Model):
    """Task 摘要只导航到真实 Run，不派生独立 PASS/FAIL。"""

    task_id: StableId
    design_id: StableId
    task_key: str
    name: str
    description: str
    status: VerificationTaskStatus
    version: int
    checksum: str
    created_by: str
    created_at: datetime
    updated_by: str
    updated_at: datetime
    latest_plan_version_id: StableId | None = None
    latest_plan_version: int | None = None
    run_count: int = 0
    latest_run_id: StableId | None = None
    latest_run_state: str | None = None
    latest_run_href: str | None = None

    @classmethod
    def from_summary(cls, summary: VerificationTaskSummary) -> VerificationTaskView:
        task = summary.task
        run_href = None
        if summary.latest_run_id is not None:
            run_href = (
                f"/api/v3/workspaces/{task.scope.tenant}/{task.scope.project}/{task.scope.workspace}"
                f"/runs/{summary.latest_run_id}"
            )
        return cls(
            task_id=task.task_id, design_id=task.design_id, task_key=task.task_key, name=task.name,
            description=task.description, status=task.status, version=task.version, checksum=task.checksum,
            created_by=task.created_by, created_at=task.created_at, updated_by=task.updated_by,
            updated_at=task.updated_at, latest_plan_version_id=summary.latest_plan_version_id,
            latest_plan_version=summary.latest_plan_version, run_count=summary.run_count,
            latest_run_id=summary.latest_run_id, latest_run_state=summary.latest_run_state,
            latest_run_href=run_href,
        )


class VerificationTaskCreatedView(V3Model):
    task: VerificationTaskView
    initial_plan: VerificationPlanVersionView | None = None


class VerificationTaskListV3(V3Model):
    items: list[VerificationTaskView]
    total: int


class VerificationTaskQueryV3(V3Model):
    design_id: StableId | None = None
    include_archived: bool = False
    limit: int = Field(ge=1, le=100)


class VerificationTaskPageV3(V3Model):
    items: list[VerificationTaskView]
    total: int = Field(ge=0)
    next_cursor: str | None = None
    has_more: bool = False
    complete: bool = False
    filters: VerificationTaskQueryV3


# ---------------------------------------------------------------- 设计（Draft → Revision）


class DesignCreateRequest(V3Model):
    """登记新设计；草稿正文另走 ``PUT .../draft``，创建本身不写字节。"""

    design_key: str = Field(pattern=DESIGN_KEY_RE, min_length=1, max_length=64)
    top_module: str = Field(min_length=1, max_length=64)
    display_name: str = Field(default="", max_length=128)


class DesignRevisionSummaryV3(V3Model):
    """一条不可变 revision 的元数据（不含 manifest 正文与文件字节）。"""

    design_revision_id: str
    design_id: str
    seq: int
    parent_revision_id: str | None = None
    restored_from: str | None = None
    snapshot_hash: str
    files_digest: str
    design_config_hash: str
    entry_file: str
    top_module: str
    verification_package: str
    file_count: int
    total_bytes: int
    message: str = ""
    created_by: str = ""
    created_at: datetime

    @classmethod
    def from_record(cls, record: DesignRevisionRecord) -> DesignRevisionSummaryV3:
        return cls(
            design_revision_id=record.design_revision_id,
            design_id=record.design_id,
            seq=record.seq,
            parent_revision_id=record.parent_revision_id,
            restored_from=record.restored_from,
            snapshot_hash=record.snapshot_hash,
            files_digest=record.files_digest,
            design_config_hash=record.design_config_hash,
            entry_file=record.entry_file,
            top_module=record.top_module,
            verification_package=record.verification_package,
            file_count=record.file_count,
            total_bytes=record.total_bytes,
            message=record.message,
            created_by=record.created_by,
            created_at=record.created_at,
        )


class DesignSummaryV3(V3Model):
    """设计列表项：只有元数据；列表查询不选 ``draft_json``（文档 §7 R1）。"""

    design_id: str
    design_key: str
    display_name: str
    status: str
    head_revision_id: str | None = None
    head_seq: int
    draft_version: int
    draft_checksum: str | None = None
    created_by: str = ""
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: DesignRecord) -> DesignSummaryV3:
        return cls(
            design_id=record.design_id,
            design_key=record.design_key,
            display_name=record.display_name,
            status=record.status,
            head_revision_id=record.head_revision_id,
            head_seq=record.head_seq,
            draft_version=record.draft_version,
            draft_checksum=record.draft_checksum,
            created_by=record.created_by,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class DesignDetailV3(DesignSummaryV3):
    """设计详情：``top_module`` 以 head revision 为准（设计行是登记时的快照）。"""

    top_module: str
    head: DesignRevisionSummaryV3 | None = None

    @classmethod
    def from_record(
        cls, record: DesignRecord, *, head: DesignRevisionRecord | None = None
    ) -> DesignDetailV3:
        return cls(
            **DesignSummaryV3.from_record(record).model_dump(),
            top_module=head.top_module if head is not None else record.top_module,
            head=None if head is None else DesignRevisionSummaryV3.from_record(head),
        )


class DesignListV3(V3Model):
    """工作区内的设计清单（按 ``updated_at`` 倒序）。"""

    items: list[DesignSummaryV3]
    total: int


class DesignDraftViewV3(V3Model):
    """服务端草稿：``version`` 是下一次保存必须回传的 ``If-Match``。

    从未保存过草稿的设计返回 ``draft: null`` 且 ``version`` 取设计行的
    ``draft_version``（新建为 0），客户端据此发起首次写入，而不是猜 404。
    """

    design_id: str
    version: int
    checksum: str | None = None
    updated_by: str | None = None
    updated_at: datetime | None = None
    draft: DesignDraftBody | None = None

    @classmethod
    def from_state(
        cls, *, design_id: str, state: DraftState | None, fallback_version: int
    ) -> DesignDraftViewV3:
        if state is None:
            return cls(design_id=design_id, version=fallback_version)
        return cls(
            design_id=design_id,
            version=state.version,
            checksum=state.checksum,
            updated_by=state.updated_by,
            updated_at=state.updated_at,
            draft=state.body,
        )


class DesignCommitRequest(V3Model):
    """提交草稿为 revision；版本不符即 409，不覆盖并发写入。"""

    expected_draft_version: int = Field(ge=0)
    message: str = Field(default="", max_length=MESSAGE_LIMIT)


class DesignCommitViewV3(V3Model):
    """提交结果；``created=false`` 表示同内容幂等命中既有 revision。"""

    design_revision_id: str
    seq: int
    snapshot_hash: str
    files_digest: str
    design_config_hash: str
    created: bool
    created_at: datetime
    message: str = ""

    @classmethod
    def from_commit(cls, result: CommitResult) -> DesignCommitViewV3:
        revision = result.revision
        return cls(
            design_revision_id=revision.design_revision_id,
            seq=revision.seq,
            snapshot_hash=revision.snapshot_hash,
            files_digest=revision.files_digest,
            design_config_hash=revision.design_config_hash,
            created=result.created,
            created_at=revision.created_at,
            message=revision.message,
        )


class DesignRevisionFileV3(V3Model):
    """revision 内的一个文件：只给路径与摘要，正文按需通过 draft/restore 取得。"""

    path: str
    role: Literal["source", "header"]
    size_bytes: int
    file_digest: str


class DesignRevisionDetailV3(V3Model):
    """revision 详情：manifest 的派生投影 + 服务端复算后的身份。

    刻意不回传原始 manifest 与 ``ArtifactRef``：位置类字段不出 API；
    ``manifest_checksum`` 足以让调用方核对服务端读到的就是这一版。
    """

    revision: DesignRevisionSummaryV3
    manifest_checksum: str
    include_dirs: list[str]
    compile_order: list[str]
    parameters: dict[str, int]
    declared_ports: list[DeclaredPort] | None = None
    constraints: list[ConstraintDigest] = Field(default_factory=list)
    design_configuration: DesignConfiguration
    files: list[DesignRevisionFileV3]

    @classmethod
    def from_snapshot(cls, snapshot: RevisionSnapshot) -> DesignRevisionDetailV3:
        manifest = snapshot.manifest
        files = [
            DesignRevisionFileV3(
                path=str(entry["path"]),
                role=str(entry.get("role", "source")),
                size_bytes=int(entry["size_bytes"]),
                file_digest=str(entry["file_digest"]),
            )
            for entry in manifest.get("files", [])
        ]
        declared = manifest.get("declared_ports")
        return cls(
            revision=DesignRevisionSummaryV3.from_record(snapshot.revision),
            manifest_checksum=snapshot.revision.manifest_ref.checksum,
            include_dirs=[str(item) for item in manifest.get("include_dirs", [])],
            compile_order=[str(item) for item in manifest.get("compile_order", [])],
            parameters={
                str(key): int(value) for key, value in dict(manifest.get("parameters", {})).items()
            },
            declared_ports=(
                None
                if declared is None
                else [DeclaredPort.model_validate(item) for item in declared]
            ),
            constraints=[
                ConstraintDigest.model_validate(item) for item in manifest.get("constraints", [])
            ],
            design_configuration=DesignConfiguration.model_validate(
                manifest["design_configuration"]
            ),
            files=files,
        )


class DesignRevisionListV3(V3Model):
    """revision 历史（``seq`` 倒序）；下一页以 ``next_before_seq`` 作为 ``before_seq``。"""

    items: list[DesignRevisionSummaryV3]
    total: int
    next_before_seq: int | None = None


class DesignRestoreRequest(V3Model):
    """恢复历史 revision 到草稿（语义 B）；不新建 revision、不改历史行。"""

    expected_draft_version: int = Field(ge=0)


class DesignFileIndexItemV3(V3Model):
    """跨 revision 文件索引的一行（派生数据，可由 manifest 重建）。"""

    design_revision_id: str
    revision_seq: int
    path: str
    role: Literal["source", "header"]
    file_digest: str
    size_bytes: int

    @classmethod
    def from_indexed(cls, item: IndexedFile) -> DesignFileIndexItemV3:
        return cls(
            design_revision_id=item.design_revision_id,
            revision_seq=item.seq,
            path=item.path,
            role=item.role,  # type: ignore[arg-type]
            file_digest=item.file_digest,
            size_bytes=item.size_bytes,
        )


class DesignFileIndexListV3(V3Model):
    """索引查询结果（``seq`` 倒序）；``total`` 是同一过滤下的命中总数。"""

    design_id: str
    items: list[DesignFileIndexItemV3]
    total: int


class DesignFileIndexRebuildRequest(V3Model):
    """``dry_run=true`` 只报告差异，不写索引；默认修复。"""

    dry_run: bool = False


class DesignFileIndexRevisionV3(V3Model):
    """一个 revision 的索引校验结果；三组路径都按字典序排列。"""

    design_revision_id: str
    seq: int
    expected: int
    stored: int
    matched: int
    missing: list[str]
    extra: list[str]
    mismatched: list[str]
    consistent: bool

    @classmethod
    def from_comparison(cls, comparison: IndexComparison) -> DesignFileIndexRevisionV3:
        return cls(
            design_revision_id=comparison.design_revision_id,
            seq=comparison.seq,
            expected=comparison.expected,
            stored=comparison.stored,
            matched=comparison.matched,
            missing=list(comparison.missing),
            extra=list(comparison.extra),
            mismatched=list(comparison.mismatched),
            consistent=comparison.consistent,
        )


class DesignFileIndexRebuildV3(V3Model):
    """重建/巡检报告；``items`` 只列写前不一致的 revision。"""

    design_id: str
    dry_run: bool
    revisions: int
    rebuilt_revisions: int
    consistent: bool
    truncated: bool = False
    items: list[DesignFileIndexRevisionV3] = Field(default_factory=list)

    @classmethod
    def from_report(cls, report: RebuildReport) -> DesignFileIndexRebuildV3:
        return cls(
            design_id=report.design_id,
            dry_run=report.dry_run,
            revisions=report.revisions,
            rebuilt_revisions=report.rebuilt_revisions,
            consistent=report.consistent,
            truncated=report.truncated,
            items=[
                DesignFileIndexRevisionV3.from_comparison(item) for item in report.items
            ],
        )


class DesignProposalLinkV3(V3Model):
    """一条 LLM 提案与 revision 的关联结论。

    ``provenance_status`` 只取 ``valid`` / ``legacy`` / ``dangling`` / ``invalid``；
    按设计列出时不会出现 ``legacy``（无 binding 的 run 不参与，见 P2-A 文档）。
    """

    proposal_id: str
    base_run_id: str
    attempt: int
    design_revision_id: str
    revision_seq: int | None = None
    node_id: str
    stage: str
    node_attempt: int
    proposal_status: str
    provenance_status: Literal["valid", "legacy", "dangling", "invalid"]
    provenance_reason: str
    rtl_checksum: str | None = None
    created_at: datetime
    confirmed_at: datetime | None = None

    @classmethod
    def from_link(cls, link: LinkedProposal) -> DesignProposalLinkV3:
        proposal = link.proposal
        return cls(
            proposal_id=proposal.proposal_id,
            base_run_id=proposal.base_run_id,
            attempt=proposal.attempt,
            design_revision_id=link.design_revision_id,
            revision_seq=link.revision_seq,
            node_id=proposal.node_id,
            stage=proposal.stage,
            node_attempt=proposal.node_attempt,
            proposal_status=proposal.status,
            provenance_status=link.provenance_status,
            provenance_reason=link.provenance_reason,
            rtl_checksum=proposal.rtl_checksum,
            created_at=proposal.created_at,
            confirmed_at=proposal.confirmed_at,
        )


class DesignProposalListV3(V3Model):
    """按设计列出的提案关联（``created_at`` 倒序）；``total`` 是本次返回条数。

    不提供无上限全量计数：每页只扫最新 200 个 binding，与页面展示口径一致。
    """

    design_id: str
    revision_id: str | None = None
    items: list[DesignProposalLinkV3]
    total: int


__all__ = [
    "ArtifactListView",
    "AuditListV3",
    "CanvasConfirmRequest",
    "CanvasConfirmView",
    "CanvasPatchChangeRequest",
    "CanvasPatchChangeView",
    "CanvasPlanView",
    "CanvasProposalDetailView",
    "CanvasProposalListV3",
    "CanvasProposalRequest",
    "CanvasProposalSummary",
    "CanvasRerunRequest",
    "ComponentReleaseListV3",
    "DesignCommitRequest",
    "DesignCommitViewV3",
    "DesignCreateRequest",
    "DesignDetailV3",
    "DesignDraftViewV3",
    "DesignFileIndexItemV3",
    "DesignFileIndexListV3",
    "DesignFileIndexRebuildRequest",
    "DesignFileIndexRebuildV3",
    "DesignFileIndexRevisionV3",
    "DesignListV3",
    "DesignProposalLinkV3",
    "DesignProposalListV3",
    "DesignRestoreRequest",
    "DesignRevisionDetailV3",
    "DesignRevisionFileV3",
    "DesignRevisionListV3",
    "DesignRevisionSummaryV3",
    "DesignSummaryV3",
    "ComponentReleaseRequest",
    "ComponentReleaseView",
    "EndpointCheckRequest",
    "EndpointCheckView",
    "EndpointCreateRequest",
    "EndpointDecisionRequest",
    "EndpointListV3",
    "EndpointTargetRequest",
    "EndpointTargetView",
    "EndpointView",
    "HealthViewV3",
    "LegacyMappingList",
    "LegacyMappingRequest",
    "LegacyMappingView",
    "MembershipListV3",
    "MembershipRequest",
    "MembershipViewV3",
    "ExecutionMetricsView",
    "ExecutionView",
    "JobCancelResponse",
    "JobListView",
    "JobSubmitRequest",
    "JobSubmitResponse",
    "JobView",
    "PluginDecisionRequest",
    "PluginListV3",
    "PluginManifestRequest",
    "PluginView",
    "ProjectCreateRequest",
    "ProviderListV3",
    "ProviderView",
    "ProviderWriteRequest",
    "RegistryCapabilityRequest",
    "RegistryCapabilityView",
    "RegistryEntryCreateRequest",
    "RegistryEntryListV3",
    "RegistryEntryView",
    "RegistryFormalTaskRequest",
    "RegistryFormalTaskView",
    "RegistryHealthRequest",
    "RegistryHealthView",
    "RegistryParamRequest",
    "RegistryParamView",
    "RegistryRevisionAppendRequest",
    "RegistryRevisionRequest",
    "RegistryRevisionView",
    "RegistrySeedRequest",
    "RegistrySeedResultV3",
    "RegistryStatusRequest",
    "RejectionView",
    "ResourceSampleView",
    "RoleView",
    "RouteDecisionView",
    "RunEventPage",
    "RunEventView",
    "ReleaseApproveRequest",
    "SchemaBudgetView",
    "SchemaValidateRequest",
    "ServiceTokenCreatedV3",
    "ServiceTokenRequest",
    "SessionViewV3",
    "SettingSpecView",
    "SettingView",
    "SettingsListV3",
    "SettingWriteRequest",
    "SimpleOk",
    "SpaceListV3",
    "SpaceViewV3",
    "ToolBindingCreatedV3",
    "ToolBindingInvalidateRequest",
    "ToolBindingListV3",
    "ToolBindingRequest",
    "ToolBindingView",
    "ToolEvidenceRequest",
    "ToolRouteRequest",
    "ToolSelectionView",
    "VisibilityRequest",
    "V3Model",
    "WorkspaceCreateRequest",
]
