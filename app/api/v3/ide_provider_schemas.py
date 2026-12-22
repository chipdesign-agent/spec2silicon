"""Remote EDA Provider 的 IDE v1 DTO（方案 §5.4）。

与 ``ide_verification_schemas.py`` 同一套约定：``IdeModel`` 一律
``extra="forbid"`` + ``frozen``，键名与域层 ``payload()`` 逐字对齐。

为什么这里几乎每个形状都手写而不是 ``dict``：provider 响应是前端判断
「这台 EDA 服务到底能不能用」的唯一依据，一旦退化成自由字典，前端就会把
*登记成功*、*探测通过*、*许可可用*、*仿真 PASS* 四件事读成同一件事
（红线 1/9）。因此：

* :attr:`ProviderFactsView.simulation_passed` 与
  :attr:`ProbeFindingsView.ran_simulation` 都是 ``StrictBool``/``Literal[False]``，
  连接探测的响应体**在类型层面就无法**表达一次仿真通过；
* 能力（``granted_stages`` / ``tools`` / ``approved_adapters``）只来自已批准的
  provider 版本，请求体里没有任何字段能手填它们；
* 配置正文直接复用域模型 :class:`RemoteProviderSpec`：品牌白名单、端点规范化、
  secret_ref 形态、超时上界都由域层判，控制器不复制第二套规则。
"""

from datetime import datetime
from typing import Literal

from pydantic import Field, StrictBool, StrictInt

from app.api.v3.ide_contract import Digest, EntityId, IdeModel
from app.registry.models import ENTRY_ID_PATTERN
from app.verification.provider_models import RemoteProviderSpec

#: DTO 级枚举：取值与领域 StrEnum 一致，但契约不随 Python 类重命名而破坏。
ProviderStatusValue = Literal["pending", "active", "blocked", "disabled", "archived"]
ProbeStateValue = Literal["running", "passed", "failed"]
ProbeFailureValue = Literal[
    "not_installed", "license_unavailable", "unsupported", "unreachable", "denied",
    "auth_failed", "protocol_mismatch", "timeout", "uncertain", "lost",
]
LicenseValue = Literal["available", "unavailable", "not_required", "not_reported"]
ProbeTransportValue = Literal["http", "scripted", "local"]
ProtocolValue = Literal["mcp", "http", "rpc"]

#: 手工启停可达的目标状态；``active`` 不在其中——它是批准的结果，不是开关。
ManageableStatusValue = Literal["blocked", "disabled", "archived"]


class DiscoveredToolView(IdeModel):
    """探测结论里的工具（``DiscoveredTool.model_dump`` 形态，带 ``signoff``）。

    与 :class:`GrantedToolView` 形状不同不是疏忽：前者是 discovery 的原始
    回填（必须回显它确实声明了 ``signoff=false``），后者是已批准能力的
    身份摘要（``identity()``）。两者各自与域层一一对应，不由控制器拼接。
    """

    name: str
    version: str
    adapter: str
    parser: str
    stages: tuple[str, ...]
    native_report: str
    license_state: LicenseValue
    #: 本平台不提供签核结论：发现结果里声明了 signoff 就契约报错。
    signoff: Literal[False]


class GrantedToolView(IdeModel):
    """已批准能力里的工具（对应 ``DiscoveredTool.identity()``）。"""

    name: str
    version: str
    adapter: str
    parser: str
    stages: tuple[str, ...]
    native_report: str
    license: LicenseValue


class ProbeFindingsView(IdeModel):
    """一次探测的四层事实 + 许可事实 + 失败归类。

    ``ran_simulation`` 固定 ``False``：任何响应体都不能声称探测跑过一次仿真，
    这样即使域层将来误改，DTO 校验也会先炸。
    """

    reachable: StrictBool
    protocol_ok: StrictBool
    auth_ok: StrictBool
    license: LicenseValue
    observed_vendor: str | None = None
    protocol_version: str | None = None
    tools: tuple[DiscoveredToolView, ...] = ()
    failure: ProbeFailureValue | None = None
    detail: str = ""
    transport: ProbeTransportValue
    ran_simulation: Literal[False]


class ProviderProbeView(IdeModel):
    """``platform_eda_provider_probes`` 的一行（对应 ``_probe_view``）。"""

    probe_id: EntityId
    state: ProbeStateValue
    started_at: datetime
    finished_at: datetime | None = None
    created_by: str
    remote_job_id: str | None = None
    capability_digest: Digest | None = None
    findings: ProbeFindingsView | None = None


class ProviderFactsView(IdeModel):
    """四个互不顶替的事实；``simulation_passed`` 恒为 ``False``。"""

    registered: StrictBool
    probe_passed: StrictBool
    license_available: StrictBool
    simulation_passed: Literal[False]


class ProviderSpecView(IdeModel):
    """回显的配置正文；与请求体同一形状，客户端可以原样重放登记。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    vendor: str
    protocol: ProtocolValue
    adapter_version: str
    endpoint_id: str
    endpoint: str
    secret_ref: str | None = None
    timeouts: dict[str, float]
    notes: str = ""


class ProviderDetailView(IdeModel):
    """``EdaProviderService.describe()`` 的投影；键一一对应，不做补全。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    provider_version_id: EntityId
    provider_id: str
    tenant_id: str
    version: StrictInt = Field(ge=1)
    status: ProviderStatusValue
    spec: ProviderSpecView
    granted_stages: tuple[str, ...] = ()
    unified_stages: tuple[str, ...] = ()
    tools: tuple[GrantedToolView, ...] = ()
    approved_adapters: tuple[tuple[str, str], ...] = ()
    source_probe_id: EntityId | None = None
    capability_digest: Digest | None = None
    license_state: LicenseValue | None = None
    created_by: str
    created_at: datetime
    connection: ProviderProbeView | None = None
    probe_count: StrictInt = Field(ge=0)
    facts: ProviderFactsView


class ProviderListItemView(IdeModel):
    """列表项：每个 provider 只出现最新版本，探测细节留给详情。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    provider_version_id: EntityId
    provider_id: str
    version: StrictInt = Field(ge=1)
    status: ProviderStatusValue
    vendor: str
    protocol: ProtocolValue
    endpoint_id: str
    granted_stages: tuple[str, ...] = ()
    unified_stages: tuple[str, ...] = ()
    source_probe_id: EntityId | None = None
    created_by: str
    created_at: datetime


class ProviderListPage(IdeModel):
    items: tuple[ProviderListItemView, ...] = Field(max_length=200)
    #: 读窗口是否被截断：``list_versions`` 每次最多 200 个版本行，
    #: 逼近上限时宁可显式说明，也不让前端把"没显示"读成"没有"。
    truncated: StrictBool


class ProviderProbePage(IdeModel):
    """探测历史页；一个版本的探测次数有界，因此不做游标，只做窗口截断。"""

    items: tuple[ProviderProbeView, ...] = Field(max_length=200)
    truncated: StrictBool


class ProviderRegisterRequest(IdeModel):
    """登记一个 provider 版本；``spec`` 完全交给域模型校验。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    provider_id: str = Field(pattern=ENTRY_ID_PATTERN.pattern)
    spec: RemoteProviderSpec


class ProviderApproveRequest(IdeModel):
    """批准必须点名"哪一条探测的结论"，不存在手填能力清单的入口。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    provider_version_id: EntityId
    probe_id: EntityId


class ProviderStatusRequest(IdeModel):
    """启停/归档；``expected_status`` 给的话由存储层做真实 CAS。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    provider_version_id: EntityId
    status: ManageableStatusValue
    expected_status: ProviderStatusValue | None = None


__all__ = [
    "DiscoveredToolView",
    "GrantedToolView",
    "ProbeFindingsView",
    "ProviderApproveRequest",
    "ProviderDetailView",
    "ProviderFactsView",
    "ProviderListItemView",
    "ProviderListPage",
    "ProviderProbePage",
    "ProviderProbeView",
    "ProviderRegisterRequest",
    "ProviderSpecView",
    "ProviderStatusRequest",
]
