"""动态工具注册表模型（D 批）。

边界与红线：

* **revision 不可变**：登记只追加新 revision，启停/移除用状态或墓碑，历史
  binding 永不删除；
* **声明不等于证据**：静态 capabilities 只是声明（``declared``），健康检查是
  另一份带 TTL 的记录，真实执行证据由原生报告另行绑定；
* **Formal 不降级**：Formal 只能用登记的 task ID，且声明的 mode 必须与请求
  一致，动态注册不能把 ``prove`` 换成 ``bmc``；
* **组件不可执行**：``component`` 是资产、``protocol_gateway`` 是传输入口，
  两者都不能被路由为 EDA 执行器；
* 参数只接受 Schema 里声明的名字与受限值（拒绝 pseudo-flag 与 shell 元字符），
  argv 永远由部署登记的命令表决定。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import InvalidRequestError
from app.runtime.whitelist import CONTAINER_ARG_PATTERN
from app.security.scope import ResourceLevel, ResourceScope

#: 注册表条目 ID：跨 revision 稳定，同一租户内唯一。
ENTRY_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
#: 参数名 / task ID / 引擎名等内部标识。
IDENTIFIER_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
#: 等价类名：与种子登记的 ``lint-text`` / ``sim-results-xml`` 一致，允许连字符。
EQUIVALENCE_CLASS_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
#: 与 ``app.scheduling.commands.COMMAND_NAME_PATTERN`` 同规则（保持解耦，重复声明）。
COMMAND_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
#: 与 Artifact checksum 相同的 71 字符形态。
SHA256_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
#: 运行绑定 ID：32 位小写十六进制。
BINDING_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
#: 参数值形态：与受管容器 argv 一致，杜绝 shell 语义。
PARAM_VALUE_PATTERN = CONTAINER_ARG_PATTERN

#: 单次路由的候选上限：防止目录异常膨胀时做无界计算。
CANDIDATE_LIMIT = 256
MAX_PARAMS = 32
MAX_PARAM_CHOICES = 32
MAX_PARAM_CHARS = 256
MAX_CAPABILITIES = 16
MAX_FORMAL_TASKS = 32
MAX_ENTRY_ID = 64

#: 健康缓存 60s，探测 timeout 10s，并发上限 2（探测本身不在本模块执行）。
HEALTH_TTL_S = 60
HEALTH_TTL_MAX_S = 3600
PROBE_TIMEOUT_S = 10
PROBE_CONCURRENCY = 2

#: 已批准的 adapter → parser 组合；未批准的组合登记后也不得进入验证路由。
APPROVED_PARSERS: Mapping[str, frozenset[str]] = {
    "cocotb": frozenset({"results-xml"}),
    "verilator": frozenset({"lint-text"}),
    "yosys": frozenset({"stat-json"}),
    "sby": frozenset({"status-file"}),
    "coverage": frozenset({"dat-report"}),
}


def is_approved_adapter(adapter: str, parser: str) -> bool:
    """adapter/parser 是否属于已批准组合。"""

    return parser in APPROVED_PARSERS.get(adapter, frozenset())


def utcnow() -> datetime:
    return datetime.now(UTC)


def aware(value: object) -> datetime | None:
    """数据库 DATETIME 统一转成带 UTC 时区；``None`` 原样返回。"""

    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    return datetime.fromisoformat(str(value)).replace(tzinfo=UTC)


class Stage(StrEnum):
    """注册表覆盖的执行阶段；``synth`` 明确为前端综合（演示级）。"""

    LINT = "lint"
    SIM = "sim"
    FORMAL = "formal"
    COV = "cov"
    SYNTH = "synth"


class EntryKind(StrEnum):
    TOOL = "tool"
    COMPONENT = "component"
    PROTOCOL_GATEWAY = "protocol_gateway"


class SourceKind(StrEnum):
    OPEN_SOURCE = "open_source"
    COMMERCIAL = "commercial"
    INTERNAL = "internal"
    PROTOCOL = "protocol"


class Ecosystem(StrEnum):
    VERILATOR = "verilator"
    COCOTB = "cocotb"
    YOSYS = "yosys"
    SBY = "sby"
    COVERAGE = "coverage"
    OPENROAD = "openroad"
    GENERIC = "generic"


class Transport(StrEnum):
    LOCAL_PROCESS = "local_process"
    DOCKER = "docker"
    MCP = "mcp"
    HTTP = "http"
    RPC = "rpc"


class EntryStatus(StrEnum):
    ENABLED = "enabled"
    DISABLED = "disabled"
    TOMBSTONED = "tombstoned"


class HealthState(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class CapabilitySource(StrEnum):
    """能力来源：声明 / 健康探测 / 真实执行证据，三者不得互相顶替。"""

    DECLARED = "declared"
    PROBED = "probed"
    EXECUTED = "executed"


class FormalMode(StrEnum):
    PROVE = "prove"
    BMC = "bmc"
    COVER = "cover"


class RejectionReason(StrEnum):
    SCOPE = "scope"
    TOMBSTONED = "tombstoned"
    DISABLED = "disabled"
    NOT_EXECUTABLE = "not_executable"
    ADAPTER_NOT_APPROVED = "adapter_not_approved"
    STAGE_UNSUPPORTED = "stage_unsupported"
    FORMAL_TASK_UNREGISTERED = "formal_task_unregistered"
    FORMAL_MODE_MISMATCH = "formal_mode_mismatch"
    FORMAL_NO_FALLBACK = "formal_no_fallback"
    PARAMS = "params"
    HEALTH = "health"
    HEALTH_UNKNOWN = "health_unknown"
    SIGNOFF_REQUIRED = "signoff_required"
    SYNTH_SIGNOFF_FORBIDDEN = "synth_signoff_forbidden"
    EQUIVALENCE_REQUIRED = "equivalence_required"
    FALLBACK_EXHAUSTED = "fallback_exhausted"
    FALLBACK_NOT_ALLOWED = "fallback_not_allowed"
    REQUESTED_UNKNOWN = "requested_unknown"
    REVISION_MISMATCH = "revision_mismatch"
    NOT_SELECTED = "not_selected"


class ParamKind(StrEnum):
    STRING = "string"
    INTEGER = "integer"
    BOOLEAN = "boolean"


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class FormalTaskRef(FrozenModel):
    """登记的 Formal task 及其**固定** mode；mode 不允许被路由改写。"""

    task_id: str = Field(min_length=1, max_length=64)
    mode: FormalMode

    @field_validator("task_id")
    @classmethod
    def _check_task(cls, value: str) -> str:
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError("task_id 必须是 1..64 位小写标识符")
        return value


class ToolCapability(FrozenModel):
    """一个阶段的能力声明；``equivalence_class`` 只用于显式回退的等价判定。"""

    stage: Stage
    native_report: str = Field(min_length=1, max_length=128)
    equivalence_class: str = Field(min_length=1, max_length=64)
    signoff: bool = False
    formal_tasks: tuple[FormalTaskRef, ...] = ()

    @field_validator("native_report")
    @classmethod
    def _check_report(cls, value: str) -> str:
        candidate = value.strip()
        if ".." in candidate or candidate.startswith("/"):
            raise ValueError("native_report 必须是登记资产内的相对路径")
        return candidate

    @field_validator("equivalence_class")
    @classmethod
    def _check_class(cls, value: str) -> str:
        if not EQUIVALENCE_CLASS_PATTERN.match(value):
            raise ValueError("equivalence_class 必须是 1..64 位小写标识符（可含 -）")
        return value

    @model_validator(mode="after")
    def _check_formal(self) -> Self:
        if self.stage is Stage.FORMAL:
            if not self.formal_tasks:
                raise ValueError("formal 能力必须登记 task ID")
        elif self.formal_tasks:
            raise ValueError("只有 formal 能力可以登记 formal_tasks")
        if self.stage is Stage.FORMAL and self.signoff:
            raise ValueError("形式任务不能声明 signoff（本平台不提供签核结论）")
        if self.stage is Stage.SYNTH and self.signoff:
            raise ValueError("综合只提供演示级结果，不得声明 signoff")
        if len({item.task_id for item in self.formal_tasks}) != len(self.formal_tasks):
            raise ValueError("formal task ID 不能重复")
        return self

    def formal_task(self, task_id: str) -> FormalTaskRef | None:
        for item in self.formal_tasks:
            if item.task_id == task_id:
                return item
        return None


class ParamSpec(FrozenModel):
    """参数 Schema；值必须能安全进入 argv（不是 shell 片段）。"""

    name: str
    kind: ParamKind = ParamKind.STRING
    required: bool = False
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    max_length: int = Field(default=64, ge=1, le=MAX_PARAM_CHARS)

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError("参数名必须是 1..64 位小写标识符")
        return value

    @field_validator("choices")
    @classmethod
    def _check_choices(cls, value: Sequence[str]) -> tuple[str, ...]:
        if len(value) > MAX_PARAM_CHOICES:
            raise ValueError(f"choices 最多 {MAX_PARAM_CHOICES} 项")
        if len(set(value)) != len(value):
            raise ValueError("choices 不能重复")
        for item in value:
            if not isinstance(item, str) or not PARAM_VALUE_PATTERN.match(item):
                raise ValueError("choices 只能包含安全字符")
            if item.startswith("-"):
                raise ValueError("choices 不能以 '-' 开头（避免伪装成 flag）")
        return tuple(value)

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if self.kind is not ParamKind.INTEGER and (
            self.minimum is not None or self.maximum is not None
        ):
            raise ValueError("只有 integer 参数可以声明 minimum/maximum")
        if self.kind is not ParamKind.STRING and self.choices:
            raise ValueError("只有 string 参数可以声明 choices")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum 不能大于 maximum")
        if self.kind is ParamKind.INTEGER and (self.minimum is None or self.maximum is None):
            raise ValueError("integer 参数必须同时声明 minimum 与 maximum")
        if self.kind is ParamKind.STRING and self.choices and self.max_length > MAX_PARAM_CHARS:
            raise ValueError("max_length 越界")
        return self

    def check(self, value: str) -> str:
        """校验单个值；失败抛 :class:`InvalidRequestError`（带字段与原因）。"""

        if not isinstance(value, str) or len(value) > self.max_length:
            raise InvalidRequestError(
                "参数值超长或类型不是字符串", param=self.name, limit=self.max_length
            )
        if not value or not PARAM_VALUE_PATTERN.match(value):
            raise InvalidRequestError("参数值包含不允许的字符", param=self.name)
        if value.startswith("-"):
            raise InvalidRequestError("参数值不能以 '-' 开头", param=self.name)
        if self.kind is ParamKind.INTEGER:
            if not re.fullmatch(r"-?\d{1,9}", value):
                raise InvalidRequestError("参数值必须是整数", param=self.name)
            number = int(value)
            if self.minimum is not None and number < self.minimum:
                raise InvalidRequestError("参数值低于下限", param=self.name, minimum=self.minimum)
            if self.maximum is not None and number > self.maximum:
                raise InvalidRequestError("参数值高于上限", param=self.name, maximum=self.maximum)
            return str(number)
        if self.kind is ParamKind.BOOLEAN:
            if value not in {"true", "false"}:
                raise InvalidRequestError("布尔参数只能是 true/false", param=self.name)
            return value
        if self.choices and value not in self.choices:
            raise InvalidRequestError("参数值不在登记选项内", param=self.name)
        return value


def validate_params(
    specs: Sequence[ParamSpec], supplied: Mapping[str, str]
) -> dict[str, str]:
    """取工具 Schema 与请求的交集：拒绝未知字段与缺失必填项。"""

    by_name = {item.name: item for item in specs}
    unknown = sorted(set(supplied) - set(by_name))
    if unknown:
        raise InvalidRequestError("参数未在工具 Schema 中声明", params=unknown)
    result: dict[str, str] = {}
    for name, spec in by_name.items():
        if name not in supplied:
            if spec.required:
                raise InvalidRequestError("缺少必填参数", param=name)
            continue
        result[name] = spec.check(supplied[name])
    return result


class RegistryRevision(FrozenModel):
    """一次不可变的能力快照；更新只能追加 ``revision + 1``。"""

    revision: int = Field(ge=1, le=10_000)
    adapter: str = Field(min_length=1, max_length=64)
    parser: str = Field(min_length=1, max_length=64)
    schema_digest: str | None = None
    command_name: str | None = None
    image_digest: str | None = None
    endpoint_ref: str | None = Field(default=None, max_length=512)
    secret_ref: str | None = Field(default=None, max_length=256)
    capabilities: tuple[ToolCapability, ...] = ()
    params: tuple[ParamSpec, ...] = ()
    note: str = Field(default="", max_length=1000)
    created_by: str = ""
    created_at: datetime = Field(default_factory=utcnow)

    @field_validator("adapter", "parser")
    @classmethod
    def _check_adapter(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value):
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
        if not COMMAND_NAME_PATTERN.match(value):
            raise ValueError("command_name 非法（只接受部署登记的命令名）")
        return value

    @model_validator(mode="after")
    def _check_shape(self) -> Self:
        if len(self.capabilities) > MAX_CAPABILITIES:
            raise ValueError(f"capabilities 最多 {MAX_CAPABILITIES} 项")
        stages = [item.stage for item in self.capabilities]
        if len(set(stages)) != len(stages):
            raise ValueError("同一 revision 内阶段能力不能重复")
        if len(self.params) > MAX_PARAMS:
            raise ValueError(f"params 最多 {MAX_PARAMS} 项")
        names = [item.name for item in self.params]
        if len(set(names)) != len(names):
            raise ValueError("参数名不能重复")
        formal = [item for item in self.capabilities if item.stage is Stage.FORMAL]
        if formal and len(formal[0].formal_tasks) > MAX_FORMAL_TASKS:
            raise ValueError(f"formal_tasks 最多 {MAX_FORMAL_TASKS} 项")
        return self

    @property
    def adapter_approved(self) -> bool:
        return is_approved_adapter(self.adapter, self.parser)

    def capability(self, stage: Stage) -> ToolCapability | None:
        for item in self.capabilities:
            if item.stage is stage:
                return item
        return None

    def stages(self) -> tuple[Stage, ...]:
        return tuple(item.stage for item in self.capabilities)


class RegistryEntry(FrozenModel):
    """工具/组件/协议网关的稳定身份；revision 内容另存。"""

    entry_id: str
    kind: EntryKind
    source_kind: SourceKind
    ecosystem: Ecosystem
    transport: Transport
    scope: ResourceScope
    display_name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    priority: int = Field(default=100, ge=0, le=1000)
    status: EntryStatus = EntryStatus.ENABLED
    current_revision: int = Field(default=1, ge=1, le=10_000)
    created_by: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @field_validator("entry_id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not ENTRY_ID_PATTERN.match(value):
            raise ValueError("entry_id 必须是 1..64 位小写标识符（可含 . _ -）")
        return value

    @model_validator(mode="after")
    def _check_scope(self) -> Self:
        if self.scope.level not in {ResourceLevel.TENANT, ResourceLevel.PROJECT}:
            raise ValueError("注册表条目只能属于团队级或项目级作用域")
        if self.kind is EntryKind.COMPONENT and self.transport is not Transport.LOCAL_PROCESS:
            # 组件是资产，没有执行传输；用 local_process 占位会让 UI 误读为可执行。
            raise ValueError("component 不应声明执行传输")
        return self

    @property
    def tenant(self) -> str:
        return self.scope.tenant

    @property
    def project(self) -> str | None:
        return self.scope.project

    def visible_in(self, scope: ResourceScope) -> bool:
        """条目对该作用域是否可见（租户级对全租户可见，项目级仅本项目）。"""

        return self.scope.covers(scope)


class HealthRecord(FrozenModel):
    """一次健康结论；过期后调用方必须回落到 ``UNKNOWN``。"""

    entry_id: str
    revision: int = Field(ge=1)
    state: HealthState = HealthState.UNKNOWN
    detail: str = Field(default="", max_length=500)
    source: str = Field(default="external_probe", max_length=64)
    checked_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _check_window(self) -> Self:
        if self.expires_at < self.checked_at:
            raise ValueError("expires_at 不能早于 checked_at")
        if self.state is HealthState.HEALTHY and not self.source:
            raise ValueError("health 结论必须标注来源，不能凭空 HEALTHY")
        return self

    @classmethod
    def unknown(cls, entry_id: str, revision: int, *, now: datetime | None = None) -> HealthRecord:
        moment = now or utcnow()
        return cls(
            entry_id=entry_id,
            revision=revision,
            state=HealthState.UNKNOWN,
            detail="尚未探测或缓存已过期",
            source="none",
            checked_at=moment,
            expires_at=moment,
        )

    def expired(self, now: datetime | None = None) -> bool:
        return (now or utcnow()) >= self.expires_at

    def state_at(self, now: datetime | None = None) -> HealthState:
        return HealthState.UNKNOWN if self.expired(now) else self.state


class RegistryCandidate(FrozenModel):
    """routing 输入：条目 + 当前 revision + 健康（缺失即 UNKNOWN）。"""

    entry: RegistryEntry
    revision: RegistryRevision
    health: HealthRecord

    @property
    def entry_id(self) -> str:
        return self.entry.entry_id


class RouteRequest(FrozenModel):
    """一次路由请求；``priority_overrides`` 来自资源/策略层，不是客户端任意值。"""

    scope: ResourceScope
    stage: Stage
    requested_entry_id: str | None = None
    params: dict[str, str] = Field(default_factory=dict)
    priority_overrides: dict[str, int] = Field(default_factory=dict)
    allow_fallback: bool = False
    allow_unverified_open_source: bool = False
    require_signoff: bool = False
    fallback_used: bool = False
    formal_task_id: str | None = None
    formal_mode: FormalMode | None = None
    now: datetime | None = None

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
    def _check_formal_task(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError("formal_task_id 非法")
        return value

    @model_validator(mode="after")
    def _check_stage(self) -> Self:
        if self.stage is Stage.FORMAL and not self.formal_task_id:
            raise ValueError("Formal 必须提交已登记的 task ID")
        if self.stage is not Stage.FORMAL and (
            self.formal_task_id is not None or self.formal_mode is not None
        ):
            raise ValueError("只有 formal 阶段可以携带 formal_task_id/formal_mode")
        if self.stage is Stage.FORMAL and self.allow_fallback:
            raise ValueError("Formal 不允许回退")
        if len(self.params) > MAX_PARAMS:
            raise ValueError(f"params 最多 {MAX_PARAMS} 项")
        return self


class ToolSelection(FrozenModel):
    """实际选中的工具（含 requested 与 actual 的差异由 RouteDecision 表达）。"""

    entry_id: str
    revision: int = Field(ge=1)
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


class CandidateRejection(FrozenModel):
    """每个淘汰候选都必须留原因，不允许静默丢弃。"""

    entry_id: str
    revision: int = Field(ge=1)
    reason: RejectionReason
    detail: str = Field(default="", max_length=200)


class RouteDecision(FrozenModel):
    """确定性路由结论：selected 或明确的拒绝原因，二者必居其一。"""

    stage: Stage
    requested_entry_id: str | None
    selected: ToolSelection | None = None
    fallback: bool = False
    fallback_reason: str = Field(default="", max_length=200)
    strict: bool = False
    params: dict[str, str] = Field(default_factory=dict)
    rejections: tuple[CandidateRejection, ...] = ()
    formal_task_id: str | None = None
    formal_mode: FormalMode | None = None
    decided_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _check_flags(self) -> Self:
        if self.fallback and self.selected is None:
            raise ValueError("回退必须有实际选中的备选工具")
        if self.fallback and not self.fallback_reason:
            raise ValueError("回退必须给出理由")
        if self.selected is None and not self.rejections:
            raise ValueError("没有选中工具时必须记录淘汰原因")
        return self

    @property
    def blocked(self) -> bool:
        return self.selected is None


class ToolBinding(FrozenModel):
    """运行与工具 revision 的不可变绑定；失效只标记，不删除历史。"""

    binding_id: str
    scope: ResourceScope
    run_id: str = Field(min_length=1, max_length=128)
    stage: Stage
    requested_entry_id: str | None = None
    requested_revision: int | None = None
    entry_id: str
    revision: int = Field(ge=1)
    fallback: bool = False
    fallback_reason: str = Field(default="", max_length=200)
    params: dict[str, str] = Field(default_factory=dict)
    evidence_checksum: str | None = None
    created_by: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    invalidated_at: datetime | None = None
    invalid_reason: str = Field(default="", max_length=200)

    @field_validator("binding_id")
    @classmethod
    def _check_binding(cls, value: str) -> str:
        if not BINDING_ID_PATTERN.match(value):
            raise ValueError("binding_id 必须是 32 位小写十六进制")
        return value

    @field_validator("evidence_checksum")
    @classmethod
    def _check_evidence(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not SHA256_PATTERN.match(value):
            raise ValueError("evidence_checksum 必须是 sha256:<64 hex>")
        return value

    @model_validator(mode="after")
    def _check_scope(self) -> Self:
        if not self.scope.executable:
            raise ValueError("工具绑定必须属于工作区级作用域")
        if self.fallback and not self.requested_entry_id:
            raise ValueError("回退绑定必须记录原始请求的工具")
        return self

    @property
    def active(self) -> bool:
        return self.invalidated_at is None


def binding_from_decision(
    decision: RouteDecision,
    *,
    binding_id: str,
    scope: ResourceScope,
    run_id: str,
    created_by: str,
    now: datetime | None = None,
) -> ToolBinding:
    """把路由结论固化成 binding；没有选中工具时拒绝生成。"""

    selected = decision.selected
    if selected is None:
        raise InvalidRequestError("没有选中工具，不能生成运行绑定", stage=decision.stage.value)
    return ToolBinding(
        binding_id=binding_id,
        scope=scope,
        run_id=run_id,
        stage=decision.stage,
        requested_entry_id=decision.requested_entry_id,
        requested_revision=(
            None
            if decision.requested_entry_id is None or decision.fallback
            else selected.revision
        ),
        entry_id=selected.entry_id,
        revision=selected.revision,
        fallback=decision.fallback,
        fallback_reason=decision.fallback_reason,
        params=dict(decision.params),
        created_by=created_by,
        created_at=now or utcnow(),
    )


def stages_of(candidates: Iterable[RegistryCandidate]) -> tuple[Stage, ...]:
    seen: list[Stage] = []
    for candidate in candidates:
        for stage in candidate.revision.stages():
            if stage not in seen:
                seen.append(stage)
    return tuple(seen)


__all__ = [
    "APPROVED_PARSERS",
    "HEALTH_TTL_MAX_S",
    "HEALTH_TTL_S",
    "PROBE_CONCURRENCY",
    "PROBE_TIMEOUT_S",
    "BINDING_ID_PATTERN",
    "CANDIDATE_LIMIT",
    "CandidateRejection",
    "CapabilitySource",
    "Ecosystem",
    "ENTRY_ID_PATTERN",
    "EQUIVALENCE_CLASS_PATTERN",
    "EntryKind",
    "EntryStatus",
    "FormalMode",
    "FormalTaskRef",
    "HealthRecord",
    "HealthState",
    "IDENTIFIER_PATTERN",
    "MAX_CAPABILITIES",
    "MAX_FORMAL_TASKS",
    "MAX_PARAMS",
    "ParamKind",
    "ParamSpec",
    "RegistryCandidate",
    "RegistryEntry",
    "RegistryRevision",
    "RejectionReason",
    "RouteDecision",
    "RouteRequest",
    "SHA256_PATTERN",
    "SourceKind",
    "Stage",
    "ToolBinding",
    "ToolCapability",
    "ToolSelection",
    "Transport",
    "aware",
    "binding_from_decision",
    "is_approved_adapter",
    "stages_of",
    "utcnow",
    "validate_params",
]
