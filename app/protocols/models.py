"""协议网关、端点审批与插件登记的领域模型（E 批）。

边界与红线：

* **默认拒绝**：endpoint 必须审批，私网/环回/云元数据默认不可达；企业私网
  只能以显式例外接入，且每次连接都要重新校验 DNS 与目标；
* **外部数据不可信**：工具描述、Schema、日志与返回文本只作为数据，永远不能
  变成系统指令；Schema 有 256KiB / 深度 16 的硬上限，且不允许外部 ``$ref``；
* **协议 success 不是 PASS**：MCP/HTTP 的 success、exit 0 或 JSON "PASS" 都
  不构成验证结论；``GatewayCallResult`` 只有在原生报告与 checksum 齐备时才能
  交给下游解析器，最终 PASS 仍由 ``results.xml`` / ``sby status`` 等决定；
* **插件只能声明**：manifest 不含可执行 Python；内部源码插件必须外部审核构建，
  以镜像 digest + 受限命令名登记，不能通过接口上传任意代码；
* 本模块纯数据与校验，不发起网络连接、不读取环境变量。
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import UnsupportedToolError
from app.registry.models import (
    MAX_CAPABILITIES,
    SHA256_PATTERN,
    EntryKind,
    RegistryRevision,
    Stage,
    ToolCapability,
    aware,
    is_approved_adapter,
    utcnow,
)
from app.security.scope import ResourceLevel, ResourceScope

#: endpoint / 插件 ID：跨版本稳定。
ENDPOINT_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
PLUGIN_ID_PATTERN = ENDPOINT_ID_PATTERN
#: 插件版本：语义化版本，不允许 ``latest`` 之类的浮动标签。
VERSION_PATTERN = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]{1,32})?$")
#: 目标主机：小写 DNS 名或 IPv4；不允许 userinfo、端口片段或下划线。
HOST_PATTERN = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$"
)
#: 与部署命令表同规则。
COMMAND_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
#: 端口绑定 ID（32 位小写十六进制），同时用于发布与调用记录。
RECORD_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
#: 调用操作名：内部动作，不接受任意路径。
OPERATION_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")

#: 外部 Schema 预算（计划 E 批固定值）。
MAX_SCHEMA_BYTES = 256 * 1024
MAX_SCHEMA_DEPTH = 16
MAX_SCHEMA_NODES = 20_000
#: 外部响应体上限；超限直接失败，不做静默截断。
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_REDIRECTS = 3
MAX_ALLOWED_HOSTS = 8
MAX_MANIFEST_COMMANDS = 16
MAX_MANIFEST_PROFILES = 32

MIN_TIMEOUT_S = 1.0
MAX_TIMEOUT_S = 120.0
DEFAULT_TIMEOUT_S = 30.0

#: 云元数据地址（AWS/GCP/Azure 与阿里云），任何例外都不放行。
METADATA_IPS: frozenset[str] = frozenset(
    {"169.254.169.254", "100.100.100.200", "fd00:ec2::254", "fe80::a9fe:a9fe"}
)


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ProtocolKind(StrEnum):
    """首批支持的连接方式；RPC/Agent 复用同一 transport 接口但未承诺全实现。"""

    MCP = "mcp"
    HTTP = "http"
    RPC = "rpc"
    AGENT = "agent"


class EndpointState(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    REVOKED = "revoked"


class NetworkClass(StrEnum):
    """解析结果分类；只有 PUBLIC（或批准的企业私网）可用。"""

    PUBLIC = "public"
    PRIVATE = "private"
    LOOPBACK = "loopback"
    LINK_LOCAL = "link_local"
    METADATA = "metadata"
    RESERVED = "reserved"


class EndpointDenial(StrEnum):
    STATE = "state"
    SCHEME = "scheme"
    USERINFO = "userinfo"
    HOST_NOT_APPROVED = "host_not_approved"
    PORT_NOT_APPROVED = "port_not_approved"
    PLAIN_HTTP_FORBIDDEN = "plain_http_forbidden"
    UNRESOLVED = "unresolved"
    LOOPBACK = "loopback"
    LINK_LOCAL = "link_local"
    METADATA = "metadata"
    PRIVATE_NOT_APPROVED = "private_not_approved"
    RESERVED = "reserved"
    REBINDING = "rebinding"
    TOO_MANY_REDIRECTS = "too_many_redirects"


class SchemaProblem(StrEnum):
    TOO_LARGE = "too_large"
    INVALID_JSON = "invalid_json"
    TOO_DEEP = "too_deep"
    TOO_MANY_NODES = "too_many_nodes"
    EXTERNAL_REF = "external_ref"
    UNSUPPORTED_REF = "unsupported_ref"


class PluginStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"


class ReleaseKind(StrEnum):
    IMAGE = "image"
    ASSET_BUNDLE = "asset_bundle"


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class GatewayFailure(StrEnum):
    RATE_LIMITED = "rate_limited"
    CIRCUIT_OPEN = "circuit_open"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    TLS = "tls"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    INVALID_RESPONSE = "invalid_response"
    RESPONSE_TOO_LARGE = "response_too_large"
    INTERNAL = "internal"


def _scope_only_shared(scope: ResourceScope) -> ResourceScope:
    if scope.level not in {ResourceLevel.TENANT, ResourceLevel.PROJECT}:
        raise ValueError("端点/插件只能登记到团队级或项目级作用域")
    return scope


class EndpointTarget(FrozenModel):
    """审批里固定的目标；查询串与片段一律不允许。"""

    scheme: str
    host: str
    port: int | None = None
    path: str = ""

    @field_validator("scheme")
    @classmethod
    def _check_scheme(cls, value: str) -> str:
        candidate = value.strip().lower()
        if candidate not in {"https", "http"}:
            raise ValueError("只支持 https/http")
        return candidate

    @field_validator("host")
    @classmethod
    def _check_host(cls, value: str) -> str:
        candidate = value.strip().lower().rstrip(".")
        if len(candidate) > 253 or not HOST_PATTERN.match(candidate):
            raise ValueError("host 必须是小写 DNS 名或 IPv4，不能包含 userinfo/端口")
        return candidate

    @field_validator("port")
    @classmethod
    def _check_port(cls, value: int | None) -> int | None:
        if value is None:
            return None
        if not 1 <= value <= 65535:
            raise ValueError("port 必须在 1..65535 之间")
        return value

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        candidate = value.strip()
        if not candidate:
            return ""
        if not candidate.startswith("/") or len(candidate) > 512:
            raise ValueError("path 必须是以 / 开头的相对路径且不超过 512 字符")
        if ".." in candidate or any(ch in candidate for ch in "?#\\ \t\r\n"):
            raise ValueError("path 不允许 ..、查询串、片段或空白")
        return candidate

    @property
    def effective_port(self) -> int:
        return self.port or (443 if self.scheme == "https" else 80)

    @property
    def uri(self) -> str:
        return f"{self.scheme}://{self.host}:{self.effective_port}{self.path}"


class EndpointApproval(FrozenModel):
    """一次审批后的连接授权；主机白名单与端口固定，不随请求变化。"""

    endpoint_id: str
    protocol: ProtocolKind
    scope: ResourceScope
    target: EndpointTarget
    host_allowlist: tuple[str, ...] = ()
    allow_private: bool = False
    private_reason: str = ""
    allow_plain_http: bool = False
    max_redirects: int = 0
    state: EndpointState = EndpointState.DRAFT
    requested_by: str = ""
    approved_by: str = ""
    approved_at: datetime | None = None
    expires_at: datetime | None = None
    note: str = Field(default="", max_length=1000)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @field_validator("endpoint_id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not ENDPOINT_ID_PATTERN.match(value):
            raise ValueError("endpoint_id 必须是 1..64 位小写标识符（可含 . _ -）")
        return value

    @field_validator("scope")
    @classmethod
    def _check_scope(cls, value: ResourceScope) -> ResourceScope:
        return _scope_only_shared(value)

    @field_validator("host_allowlist")
    @classmethod
    def _check_hosts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        cleaned: list[str] = []
        for item in value:
            candidate = item.strip().lower().rstrip(".")
            if not HOST_PATTERN.match(candidate):
                raise ValueError("host_allowlist 只能包含小写 DNS 名或 IPv4")
            if candidate not in cleaned:
                cleaned.append(candidate)
        if len(cleaned) > MAX_ALLOWED_HOSTS:
            raise ValueError(f"host_allowlist 最多 {MAX_ALLOWED_HOSTS} 项")
        return tuple(cleaned)

    @field_validator("max_redirects")
    @classmethod
    def _check_redirects(cls, value: int) -> int:
        if not 0 <= value <= MAX_REDIRECTS:
            raise ValueError(f"max_redirects 必须在 0..{MAX_REDIRECTS} 之间")
        return value

    @model_validator(mode="after")
    def _check_policy(self) -> Self:
        allowed = self.host_allowlist or (self.target.host,)
        if self.target.host not in allowed:
            raise ValueError("host_allowlist 必须包含已审批的目标主机")
        if self.allow_private and len(self.private_reason.strip()) < 8:
            raise ValueError("允许私网必须写明例外原因")
        if len(self.private_reason) > 500:
            raise ValueError("private_reason 最多 500 字符")
        if self.allow_plain_http and not (self.allow_private and self.private_reason):
            raise ValueError("明文 http 只能作为已批准的企业私网例外")
        if self.target.scheme == "http" and not self.allow_plain_http:
            raise ValueError("默认要求 TLS；http 目标必须显式批准为例外")
        if self.state is EndpointState.APPROVED:
            if not self.approved_by or self.approved_at is None:
                raise ValueError("批准的端点必须记录批准人与时间")
            if self.expires_at is not None and self.expires_at <= self.approved_at:
                raise ValueError("expires_at 必须晚于批准时间")
        return self

    def active(self, *, now: datetime | None = None) -> bool:
        moment = now or utcnow()
        if self.state is not EndpointState.APPROVED:
            return False
        return self.expires_at is None or moment < self.expires_at

    def approve(
        self, *, actor: str, now: datetime, expires_at: datetime | None = None
    ) -> EndpointApproval:
        return EndpointApproval.model_validate(
            {
                **self.model_dump(),
                "state": EndpointState.APPROVED,
                "approved_by": actor,
                "approved_at": now,
                "expires_at": expires_at,
                "updated_at": now,
            }
        )

    def revoke(self, *, actor: str, now: datetime) -> EndpointApproval:
        return EndpointApproval.model_validate(
            {
                **self.model_dump(),
                "state": EndpointState.REVOKED,
                "approved_by": actor,
                "updated_at": now,
            }
        )


class EndpointDecision(FrozenModel):
    """一次 SSRF 校验结论：放行或明确拒绝原因。"""

    allowed: bool
    denial: EndpointDenial | None = None
    target_uri: str = ""
    resolved_ips: tuple[str, ...] = ()
    host_class: NetworkClass | None = None
    detail: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def _check_shape(self) -> Self:
        if self.allowed and self.denial is not None:
            raise ValueError("放行结论不能同时带拒绝原因")
        if not self.allowed and self.denial is None:
            raise ValueError("拒绝结论必须给出原因")
        return self


class SchemaBudgetResult(FrozenModel):
    """外部 Schema 预算校验结果；``ok`` 必须与问题列表一致。"""

    ok: bool
    size_bytes: int = Field(ge=0)
    max_depth: int = Field(ge=0)
    nodes: int = Field(ge=0)
    problems: tuple[SchemaProblem, ...] = ()

    @model_validator(mode="after")
    def _check_ok(self) -> Self:
        if self.ok != (not self.problems):
            raise ValueError("ok 必须与问题列表一致")
        return self


class RateLimitPolicy(FrozenModel):
    capacity: int = Field(default=10, ge=1, le=1000)
    refill_per_s: float = Field(default=1.0, gt=0.0, le=1000.0)


class CircuitPolicy(FrozenModel):
    failure_threshold: int = Field(default=5, ge=1, le=100)
    open_s: int = Field(default=30, ge=1, le=3600)
    half_open_successes: int = Field(default=1, ge=1, le=10)


class PluginManifest(FrozenModel):
    """插件声明：能力、Schema 指纹、镜像 digest 与受限命令名。

    这里没有源码字段：内部插件必须先在外部完成审核构建，再以镜像 digest
    登记；``extra="forbid"`` 保证客户端不能夹带可执行内容。
    """

    plugin_id: str
    version: str
    kind: EntryKind
    adapter: str = Field(min_length=1, max_length=64)
    parser: str = Field(min_length=1, max_length=64)
    schema_digest: str | None = None
    image_digest: str
    capabilities: tuple[ToolCapability, ...]
    command_names: tuple[str, ...] = ()
    profiles: tuple[str, ...] = ()
    source_license: str = Field(min_length=1, max_length=200)
    status: PluginStatus = PluginStatus.DRAFT
    reviewed_build: bool = False
    submitted_by: str = ""
    submitted_at: datetime = Field(default_factory=utcnow)
    decided_by: str = ""
    decided_at: datetime | None = None
    note: str = Field(default="", max_length=1000)

    @field_validator("plugin_id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not PLUGIN_ID_PATTERN.match(value):
            raise ValueError("plugin_id 必须是 1..64 位小写标识符（可含 . _ -）")
        return value

    @field_validator("version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        if not VERSION_PATTERN.match(value):
            raise ValueError("version 必须是语义化版本（不接受 latest）")
        return value

    @field_validator("kind")
    @classmethod
    def _check_kind(cls, value: EntryKind) -> EntryKind:
        if value not in {EntryKind.TOOL, EntryKind.COMPONENT}:
            raise ValueError("插件只能是 tool 或 component；协议网关走端点审批")
        return value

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

    @field_validator("command_names")
    @classmethod
    def _check_commands(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) > MAX_MANIFEST_COMMANDS:
            raise ValueError(f"command_names 最多 {MAX_MANIFEST_COMMANDS} 项")
        if len(set(value)) != len(value):
            raise ValueError("command_names 不能重复")
        for item in value:
            if not COMMAND_NAME_PATTERN.match(item):
                raise ValueError("command_names 只能是部署命令表里的命令名")
        return value

    @field_validator("profiles")
    @classmethod
    def _check_profiles(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) > MAX_MANIFEST_PROFILES:
            raise ValueError(f"profiles 最多 {MAX_MANIFEST_PROFILES} 项")
        for item in value:
            if not ENDPOINT_ID_PATTERN.match(item):
                raise ValueError("profiles 只能引用已登记的 Profile 名")
        return tuple(dict.fromkeys(value))

    @model_validator(mode="after")
    def _check_shape(self) -> Self:
        if not self.capabilities:
            raise ValueError("插件必须声明至少一个阶段能力")
        if len(self.capabilities) > MAX_CAPABILITIES:
            raise ValueError(f"capabilities 最多 {MAX_CAPABILITIES} 项")
        stages = [item.stage for item in self.capabilities]
        if len(set(stages)) != len(stages):
            raise ValueError("同一插件的阶段能力不能重复")
        if self.kind is EntryKind.TOOL:
            if not is_approved_adapter(self.adapter, self.parser):
                raise ValueError(f"{self.adapter}/{self.parser} 未获批准，不能进入验证路由")
            if not self.command_names:
                raise ValueError("tool 插件必须登记至少一个受限命令名")
        elif self.command_names:
            raise ValueError("component 是资产，不能登记执行命令")
        if self.status is PluginStatus.APPROVED:
            if not self.reviewed_build:
                raise ValueError("批准前必须完成构建审核")
            if not self.decided_by or self.decided_at is None:
                raise ValueError("批准必须记录审核人与时间")
        if self.status in {PluginStatus.REJECTED, PluginStatus.REVOKED} and not self.decided_by:
            raise ValueError("驳回/撤销必须记录审核人")
        if self.status is PluginStatus.DRAFT and (self.decided_by or self.decided_at):
            raise ValueError("草稿不能携带审核结论")
        return self

    @property
    def routable(self) -> bool:
        """只有已批准、已审核构建且带镜像 digest 的插件可进入路由。"""

        return (
            self.status is PluginStatus.APPROVED
            and self.reviewed_build
            and bool(self.image_digest)
        )

    def decide(
        self,
        status: PluginStatus,
        *,
        actor: str,
        now: datetime,
        reviewed_build: bool | None = None,
        note: str | None = None,
    ) -> PluginManifest:
        payload = {
            **self.model_dump(),
            "status": status,
            "decided_by": actor,
            "decided_at": now,
            "reviewed_build": self.reviewed_build if reviewed_build is None else reviewed_build,
            "note": self.note if note is None else note,
        }
        return PluginManifest.model_validate(payload)

    def revision(self) -> RegistryRevision:
        """插件 manifest 对应的注册表 revision 1（D 批路由用）。"""

        return RegistryRevision(
            revision=1,
            adapter=self.adapter,
            parser=self.parser,
            schema_digest=self.schema_digest,
            command_name=self.command_names[0] if self.command_names else None,
            image_digest=self.image_digest,
            capabilities=self.capabilities,
            note=f"plugin {self.plugin_id} {self.version}",
        )


class ComponentRelease(FrozenModel):
    """私有组件/资产发布：镜像或批准资产包，二者只能选一种。"""

    release_id: str
    plugin_id: str
    version: str
    kind: ReleaseKind
    image_digest: str | None = None
    artifact_checksum: str | None = None
    profiles: tuple[str, ...] = ()
    source_license: str = Field(min_length=1, max_length=200)
    approved: bool = False
    approved_by: str = ""
    approved_at: datetime | None = None
    created_by: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    note: str = Field(default="", max_length=1000)

    @field_validator("release_id")
    @classmethod
    def _check_release(cls, value: str) -> str:
        if not RECORD_ID_PATTERN.match(value):
            raise ValueError("release_id 必须是 32 位小写十六进制")
        return value

    @field_validator("plugin_id")
    @classmethod
    def _check_plugin(cls, value: str) -> str:
        if not PLUGIN_ID_PATTERN.match(value):
            raise ValueError("plugin_id 非法")
        return value

    @field_validator("version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        if not VERSION_PATTERN.match(value):
            raise ValueError("version 必须是语义化版本")
        return value

    @field_validator("image_digest", "artifact_checksum")
    @classmethod
    def _check_digest(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not SHA256_PATTERN.match(value):
            raise ValueError("digest/checksum 必须是 sha256:<64 hex>")
        return value

    @model_validator(mode="after")
    def _check_shape(self) -> Self:
        if self.kind is ReleaseKind.IMAGE:
            if not self.image_digest or self.artifact_checksum:
                raise ValueError("image 发布必须只有 image_digest")
        elif not self.artifact_checksum or self.image_digest:
            raise ValueError("asset_bundle 发布必须只有 artifact_checksum")
        if self.approved:
            if not self.approved_by or self.approved_at is None:
                raise ValueError("发布的批准必须记录批准人与时间")
        elif self.approved_by or self.approved_at is not None:
            raise ValueError("未批准的发布不能带批准人")
        return self

    def approve(self, *, actor: str, now: datetime) -> ComponentRelease:
        return ComponentRelease.model_validate(
            {
                **self.model_dump(),
                "approved": True,
                "approved_by": actor,
                "approved_at": now,
            }
        )


class GatewayCallResult(FrozenModel):
    """一次协议调用的归档记录；**永远不**由传输层给出 PASS。"""

    call_id: str
    endpoint_id: str
    protocol: ProtocolKind
    target_uri: str = Field(max_length=1024)
    transported: bool = False
    exit_code: int | None = None
    duration_ms: int = Field(default=0, ge=0)
    response_digest: str | None = None
    native_report: str | None = None
    native_report_checksum: str | None = None
    failure: GatewayFailure | None = None
    detail: str = Field(default="", max_length=500)

    @field_validator("call_id")
    @classmethod
    def _check_call(cls, value: str) -> str:
        if not RECORD_ID_PATTERN.match(value):
            raise ValueError("call_id 必须是 32 位小写十六进制")
        return value

    @field_validator("response_digest", "native_report_checksum")
    @classmethod
    def _check_digest(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not SHA256_PATTERN.match(value):
            raise ValueError("digest/checksum 必须是 sha256:<64 hex>")
        return value

    @field_validator("native_report")
    @classmethod
    def _check_report(cls, value: str | None) -> str | None:
        if value is None:
            return None
        candidate = value.strip()
        if not candidate or candidate.startswith("/") or ".." in candidate:
            raise ValueError("native_report 必须是登记资产内的相对路径")
        return candidate

    @model_validator(mode="after")
    def _check_shape(self) -> Self:
        if self.failure is not None and self.native_report is not None:
            raise ValueError("失败的调用不能携带原生证据")
        if (self.native_report is None) != (self.native_report_checksum is None):
            raise ValueError("原生报告必须同时给出路径与 checksum")
        return self

    @property
    def evidence_ready(self) -> bool:
        """是否具备交给原生解析器的证据（不是 PASS）。"""

        return (
            self.failure is None
            and self.native_report is not None
            and self.native_report_checksum is not None
        )

    @property
    def is_verification_pass(self) -> bool:
        """协议层永远不产生 PASS；PASS 只能由原生报告解析器给出。"""

        return False

    def require_native_evidence(self) -> tuple[str, str]:
        """取原生报告引用；缺失时明确 UNSUPPORTED，不用 success 顶替。"""

        if not self.evidence_ready:
            raise UnsupportedToolError(
                "协议调用没有原生报告，不能作为验证结论",
                endpoint_id=self.endpoint_id,
                protocol=self.protocol.value,
                failure=None if self.failure is None else self.failure.value,
            )
        assert self.native_report is not None and self.native_report_checksum is not None
        return self.native_report, self.native_report_checksum


def stages_covered(capabilities: tuple[ToolCapability, ...]) -> tuple[Stage, ...]:
    return tuple(item.stage for item in capabilities)


__all__ = [
    "COMMAND_NAME_PATTERN",
    "DEFAULT_TIMEOUT_S",
    "ENDPOINT_ID_PATTERN",
    "MAX_ALLOWED_HOSTS",
    "MAX_MANIFEST_COMMANDS",
    "MAX_MANIFEST_PROFILES",
    "MAX_REDIRECTS",
    "MAX_RESPONSE_BYTES",
    "MAX_SCHEMA_BYTES",
    "MAX_SCHEMA_DEPTH",
    "MAX_SCHEMA_NODES",
    "MAX_TIMEOUT_S",
    "METADATA_IPS",
    "MIN_TIMEOUT_S",
    "OPERATION_PATTERN",
    "PLUGIN_ID_PATTERN",
    "RECORD_ID_PATTERN",
    "VERSION_PATTERN",
    "CircuitPolicy",
    "CircuitState",
    "ComponentRelease",
    "EndpointApproval",
    "EndpointDecision",
    "EndpointDenial",
    "EndpointState",
    "EndpointTarget",
    "FrozenModel",
    "GatewayCallResult",
    "GatewayFailure",
    "NetworkClass",
    "PluginManifest",
    "PluginStatus",
    "ProtocolKind",
    "RateLimitPolicy",
    "ReleaseKind",
    "SchemaBudgetResult",
    "SchemaProblem",
    "stages_covered",
]
