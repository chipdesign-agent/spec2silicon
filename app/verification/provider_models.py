"""远程 EDA Provider 的领域契约（对应 unified_15 的 provider 两张表）。

方案 §5.4 把四件事明确分开，本模块用类型把它固化下来：

* **登记成功** —— :class:`RemoteProviderSpec` 通过校验并写入版本行，只说明"管理员
  提交了这样一份配置"，``status`` 落在 ``pending``，能力集为空；
* **探测结论** —— :class:`ProbeFindings` 里 ``reachable`` / ``protocol_ok`` /
  ``auth_ok`` / ``tools`` 是四个互相独立的事实，前一个不成立时后一个必须为假，
  由 :meth:`ProbeFindings._check_layers` 拦住"连不上却报告已认证"这类伪造；
* **许可可用** —— :class:`LicenseState`，与上面三条正交；
* **仿真 PASS** —— 本模块**没有**任何字段能表达它：``ran_simulation`` 被钉死为
  ``False``，试图置真直接校验失败（红线 1/9）。协议层能给出的最好结论也只是
  "拿到了可解析的原生报告"。

不得越过的边界：

* 能力（哪些阶段可用、原生报告叫什么）只能来自 **discovery 回填 + 管理员批准**：
  :attr:`RemoteProviderSpec.vendor` 只是候选品牌，必须被探测的
  ``observed_vendor`` 印证；:meth:`ProviderVersionRecord.grant` 只接受探测产物；
* ``endpoint`` 不是自由 URL：它必须等于一条**已批准**的网关端点审批的目标 URI，
  端点 ID 记在 ``capabilities_json`` 里，SSRF 判定继续在
  :class:`app.protocols.gateway.ProtocolGateway` 单点做；
* ``secret_ref`` 只是引用（``^[a-z][a-z0-9_.-]{0,63}$`` → ``CDA_SECRET_*``），
  本模块从不接受、也不回显凭据物料；
* 版本行与探测行都只追加/终态化：迟到结果不得覆写已终结的探测
  （:class:`ProbeState` 的 ``passed``/``failed`` 是终态）。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, StrictBool, field_validator, model_validator

from app.models.rtl_bundle import text_bundle_digest
from app.protocols.models import ENDPOINT_ID_PATTERN, MAX_TIMEOUT_S, EndpointTarget
from app.protocols.security import SECRET_REF_PATTERN
from app.registry.models import Stage, is_approved_adapter
from app.security.scope import ResourceScope
from app.workflow.unified.models import Checksum, Contract, StageKind

#: 对外领域模型标识（``capabilities_json`` 内层带 schema 判别式）。
PROVIDER_MODEL_ID = "eda-provider@1"
SPEC_SCHEMA_VERSION = 1

#: 已知品牌目录：客户端只能从中挑一个**候选**，真实品牌由探测印证。
PROVIDER_VENDORS: frozenset[str] = frozenset({"vcs", "xcelium", "questa", "arbitrary"})
#: 远程传输协议；``local_process`` / ``docker`` 属于本地容器执行域，不在此登记。
PROVIDER_PROTOCOLS: frozenset[str] = frozenset({"mcp", "http", "rpc"})

#: provider 能承担的 DAG 阶段（不含 schematic：那是设计侧产物，不是 EDA 执行）。
PROVIDER_STAGE_KINDS: frozenset[StageKind] = frozenset({
    StageKind.LINT, StageKind.SIMULATION, StageKind.FORMAL, StageKind.COVERAGE,
    StageKind.MUTATION, StageKind.SYNTHESIS, StageKind.NETLIST,
})
#: 与 ``app.registry.models.Stage`` 的对应关系（批准目录/路由沿用 Stage 词汇）。
STAGE_KIND_TO_REGISTRY: dict[StageKind, Stage] = {
    StageKind.LINT: Stage.LINT, StageKind.SIMULATION: Stage.SIM,
    StageKind.FORMAL: Stage.FORMAL, StageKind.COVERAGE: Stage.COV,
    StageKind.SYNTHESIS: Stage.SYNTH,
}

_VENDOR_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_IDENT_PATTERN = re.compile(r"^[a-z][a-z0-9_.+-]{0,79}$")
_ADAPTER_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
#: 单次远程调用的硬上界：与协议网关保持同一个数字，超出会被 ``plan()`` 直接拒。
MAX_GATEWAY_TIMEOUT_S = MAX_TIMEOUT_S

#: 单次探测的挂钟上限：超过即由存储层判为 ``lost``，不永远停在 running。
PROBE_DEADLINE_S = 300
#: 一个 provider 版本最多登记的能力条数（MUTATION/COVERAGE 之类各一条即可）。
MAX_PROVIDER_TOOLS = 16


class ProviderStatus(StrEnum):
    """provider 版本的生命周期；只有 ACTIVE 能被调度器派发。"""

    PENDING = "pending"
    ACTIVE = "active"
    BLOCKED = "blocked"
    DISABLED = "disabled"
    ARCHIVED = "archived"


class ProbeState(StrEnum):
    """连接探测自身的进度；``passed`` 只表示拿到了完整探测结论。"""

    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"


class LicenseState(StrEnum):
    """许可事实：与"可达 / 协议 / 认证"三件事互不顶替。"""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    NOT_REQUIRED = "not_required"
    NOT_REPORTED = "not_reported"


class ProbeFailure(StrEnum):
    """探测失败的归类；命名与红线 2 一致，缺工具就是 NOT_INSTALLED。"""

    NOT_INSTALLED = "not_installed"
    LICENSE_UNAVAILABLE = "license_unavailable"
    UNSUPPORTED = "unsupported"
    UNREACHABLE = "unreachable"
    DENIED = "denied"
    AUTH_FAILED = "auth_failed"
    PROTOCOL_MISMATCH = "protocol_mismatch"
    TIMEOUT = "timeout"
    UNCERTAIN = "uncertain"
    LOST = "lost"


class ProviderTimeouts(Contract):
    """各环节的独立超时；把 submit 和 query 混成一个数字会掩盖“提交成功但结果未知”。

    这里每一项都是**一次 HTTP 往返的预算**，因此不得越过协议网关的
    :data:`app.protocols.models.MAX_TIMEOUT_S`；远程作业本身可以跑很久，
    那是 ``SubmitRequest.timeout_s`` 声明的产物预算，靠轮询跟踪而不是拉长单次调用。
    """

    connect_s: float = Field(default=5.0, gt=0, le=30.0)
    discover_s: float = Field(default=10.0, gt=0, le=MAX_GATEWAY_TIMEOUT_S)
    submit_s: float = Field(default=30.0, gt=0, le=MAX_GATEWAY_TIMEOUT_S)
    query_s: float = Field(default=15.0, gt=0, le=MAX_GATEWAY_TIMEOUT_S)
    cancel_s: float = Field(default=15.0, gt=0, le=MAX_GATEWAY_TIMEOUT_S)
    collect_s: float = Field(default=60.0, gt=0, le=MAX_GATEWAY_TIMEOUT_S)
    poll_interval_s: float = Field(default=5.0, ge=0.5, le=300.0)

    def payload(self) -> dict[str, float]:
        return {
            "connect_s": self.connect_s, "discover_s": self.discover_s,
            "submit_s": self.submit_s, "query_s": self.query_s,
            "cancel_s": self.cancel_s, "collect_s": self.collect_s,
            "poll_interval_s": self.poll_interval_s,
        }


class DiscoveredTool(Contract):
    """discovery 回填的一个工具身份；不是客户端可以手填的字段。"""

    name: str = Field(pattern=_IDENT_PATTERN.pattern, max_length=80)
    version: str = Field(min_length=1, max_length=80)
    adapter: str = Field(pattern=_ADAPTER_PATTERN.pattern)
    parser: str = Field(pattern=_ADAPTER_PATTERN.pattern)
    stages: tuple[StageKind, ...] = Field(min_length=1, max_length=len(PROVIDER_STAGE_KINDS))
    native_report: str = Field(min_length=1, max_length=128)
    license_state: LicenseState = LicenseState.NOT_REPORTED
    #: 本平台不提供签核结论：远程 provider 也不能声明 signoff。
    signoff: Literal[False] = False

    @field_validator("stages")
    @classmethod
    def _check_stages(cls, value: tuple[StageKind, ...]) -> tuple[StageKind, ...]:
        unknown = [str(item) for item in value if item not in PROVIDER_STAGE_KINDS]
        if unknown:
            raise ValueError(f"阶段不在 provider 允许列表: {sorted(set(unknown))}")
        if len(set(value)) != len(value):
            raise ValueError("同一工具登记的能力阶段不能重复")
        return tuple(sorted(value, key=str))

    @field_validator("native_report")
    @classmethod
    def _check_report(cls, value: str) -> str:
        candidate = value.strip()
        if candidate.startswith("/") or ".." in candidate:
            raise ValueError("native_report 必须是登记资产内的相对路径")
        return candidate

    @property
    def adapter_approved(self) -> bool:
        return is_approved_adapter(self.adapter, self.parser)

    def identity(self) -> dict[str, Any]:
        return {
            "name": self.name, "version": self.version, "adapter": self.adapter,
            "parser": self.parser, "stages": [str(item) for item in self.stages],
            "native_report": self.native_report, "license": self.license_state.value,
        }


class ProbeFindings(Contract):
    """一次连接探测的结论；四个事实分层成立，任何跳层都是伪造。"""

    reachable: StrictBool
    protocol_ok: StrictBool
    auth_ok: StrictBool
    #: 许可事实：provider 报了才算，没报就是 NOT_REPORTED（不等于可用）。
    license: LicenseState = LicenseState.NOT_REPORTED
    observed_vendor: str | None = Field(default=None, pattern=_VENDOR_PATTERN.pattern)
    protocol_version: str | None = Field(default=None, max_length=64)
    tools: tuple[DiscoveredTool, ...] = Field(default=(), max_length=MAX_PROVIDER_TOOLS)
    failure: ProbeFailure | None = None
    #: 已经过 :func:`app.protocols.security.redact_secret` 处理的简短说明。
    detail: str = Field(default="", max_length=500)
    #: 结论来自哪条通道：``http`` 是真实网络，``scripted`` 是测试夹具回放，
    #: ``local`` 是宿主 PATH/环境变量检查（不联网也不执行）。三者不可互顶：
    #: 归档必须能看出这一位，否则回放会被冒充成现场探测（同 ``mcp_transport`` 约定）。
    transport: Literal["http", "mcp", "scripted", "local"] = "http"
    #: 钉死为 False：连接探测绝不执行仿真，也就无法把探测当 PASS（红线 1/9）。
    ran_simulation: Literal[False] = False

    @model_validator(mode="after")
    def _check_layers(self) -> Self:
        if not self.reachable and (self.protocol_ok or self.auth_ok or self.tools):
            raise ValueError("目标不可达时不得声明协议、认证或工具发现成功")
        if self.reachable and not self.protocol_ok and (self.auth_ok or self.tools):
            raise ValueError("协议未握手时不得声明认证或工具发现成功")
        if self.protocol_ok and not self.auth_ok and self.tools:
            raise ValueError("未通过认证时不得声明工具发现成功")
        if self.tools and (self.observed_vendor is None or not self.auth_ok):
            raise ValueError("工具发现必须同时给出被印证的 vendor")
        if not self.tools and self.failure is None:
            raise ValueError("没有发现任何工具时必须给出失败归类")
        if self.failure in {ProbeFailure.NOT_INSTALLED, ProbeFailure.LICENSE_UNAVAILABLE} \
                and self.tools:
            raise ValueError("确定性不可用结论与已发现工具不能并存")
        return self

    @property
    def grants_capabilities(self) -> bool:
        """四层全通 + 品牌被印证：这是批准能力唯一可能的来源。"""

        return bool(self.reachable and self.protocol_ok and self.auth_ok and self.tools)

    def capabilities(self) -> dict[str, Any]:
        """写入 ``platform_eda_provider_probes.result_json`` 的正文。"""

        return self.model_dump(mode="json")

    def capability_digest(self) -> str:
        """能力指纹：工具清单 **加上这次观测走的通道**。

        把 transport 揉进摘要，是为了让"同一批能力"在回放与真实现场之间天然
        是两个不同的指纹，读路径无法拿 scripted 的结论顶替 http 的批准依据。
        """

        payload = json.dumps(
            {
                "transport": self.transport,
                "tools": [tool.identity() for tool in sorted(self.tools, key=lambda item: item.name)],
            },
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        )
        return f"sha256:{hashlib.sha256(payload.encode('utf-8')).hexdigest()}"


class RemoteProviderSpec(Contract):
    """一个 provider 版本的可编辑正文；没有 URL 之外的自由目标、没有 argv、没有凭据。"""

    schema_version: Literal[1] = Field(default=SPEC_SCHEMA_VERSION, alias="schema")
    vendor: Annotated[str, Field(pattern=_VENDOR_PATTERN.pattern)]
    protocol: Literal["mcp", "http", "rpc"]
    adapter_version: str = Field(pattern=_IDENT_PATTERN.pattern, max_length=64)
    #: 已批准网关端点的 ID；真实目标只由该审批决定。
    endpoint_id: str = Field(pattern=ENDPOINT_ID_PATTERN.pattern)
    #: 冗余存下来的审批目标 URI，便于审计；写入前必须与审批逐字相等。
    endpoint: str = Field(min_length=8, max_length=255)
    secret_ref: str | None = Field(default=None, pattern=SECRET_REF_PATTERN.pattern)
    timeouts: ProviderTimeouts = ProviderTimeouts()
    notes: str = Field(default="", max_length=500)

    @field_validator("vendor")
    @classmethod
    def _known_vendor(cls, value: str) -> str:
        if value not in PROVIDER_VENDORS:
            raise ValueError(f"未知 provider 品牌: {value}")
        return value

    @model_validator(mode="after")
    def _canonical_endpoint(self) -> Self:
        # 目标必须是 EndpointTarget 规范化后的字面量（带端口、无 userinfo/查询串/片段），
        # 否则“同一个端点”会因为多一个斜杠而存出两个身份，审批对账也会飘。
        try:
            target = EndpointTarget.model_validate(_split_endpoint(self.endpoint))
        except ValueError as exc:
            raise ValueError(f"endpoint 不是规范化的审批目标: {exc}") from exc
        if target.uri != self.endpoint:
            raise ValueError("endpoint 必须逐字等于审批目标 URI")
        return self

    def payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)

    @property
    def checksum(self) -> Checksum:
        return text_bundle_digest(self.payload())


def _split_endpoint(value: str) -> dict[str, object]:
    """把绝对 URI 拆成 :class:`EndpointTarget` 的字段；非法形态直接报错。"""

    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.netloc or parts.username or parts.password:
        raise ValueError("endpoint 必须是 http(s) 绝对 URI 且不含凭据")
    if parts.query or parts.fragment:
        raise ValueError("endpoint 不得携带查询串或片段")
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise ValueError("endpoint 缺少主机名")
    return {"scheme": parts.scheme, "host": host, "port": parts.port, "path": parts.path}


@dataclass(frozen=True)
class ProviderVersionRecord:
    """``platform_eda_provider_versions`` 的一行；能力只在探测后被批准。"""

    provider_version_id: str
    tenant_id: str
    provider_id: str
    scope: ResourceScope
    version: int
    spec: RemoteProviderSpec
    status: ProviderStatus
    #: ``{"granted": [...], "source_probe_id": ..., "capability_digest": ..., "approved_by": ...}``
    capabilities: dict[str, Any]
    checksum: str
    created_by: str
    created_at: datetime

    @property
    def granted_stages(self) -> tuple[StageKind, ...]:
        raw = self.capabilities.get("granted") or ()
        return tuple(StageKind(str(item)) for item in raw)

    @property
    def granted_tools(self) -> tuple[DiscoveredTool, ...]:
        raw = self.capabilities.get("tools") or ()
        return tuple(DiscoveredTool.model_validate(item) for item in raw)

    @property
    def source_probe_id(self) -> str | None:
        value = self.capabilities.get("source_probe_id")
        return None if value is None else str(value)

    @property
    def capability_digest(self) -> str | None:
        value = self.capabilities.get("capability_digest")
        return None if value is None else str(value)

    def supports(self, kind: StageKind) -> bool:
        return self.status is ProviderStatus.ACTIVE and kind in self.granted_stages

    @property
    def unified_stages(self) -> tuple[str, ...]:
        """Approved contract supported by the unified publisher, not live health."""
        if (not self.supports(StageKind.SIMULATION) or not self.source_probe_id
                or self.spec.protocol not in {"http", "mcp"}
                or self.capabilities.get("license_state") == LicenseState.UNAVAILABLE.value):
            return ()
        tool = self.tool_for_report("results.xml")
        if (tool is None or tool.adapter != "cocotb" or tool.parser != "results-xml"
                or StageKind.SIMULATION not in tool.stages or tool.license_state is LicenseState.UNAVAILABLE):
            return ()
        return ("simulation",)

    def approved_adapters(self) -> tuple[tuple[str, str], ...]:
        """已批准且 adapter/parser 组合仍在白名单里的条目。"""

        return tuple(
            (tool.adapter, tool.parser) for tool in self.granted_tools if tool.adapter_approved
        )

    def tool_for_report(self, filename: str) -> DiscoveredTool | None:
        """按原生报告文件名反查已批准的工具身份；查不到就是没批准。

        执行侧拿到一份 ``results.xml`` 必须能回答“是哪个工具的哪个版本、经
        哪个 parser 产出的”，否则证据不可归因，不能当成成功发布。
        """

        return next(
            (tool for tool in self.granted_tools
             if tool.native_report == filename and tool.adapter_approved),
            None,
        )

    def registry_stages(self) -> tuple[Stage, ...]:
        return tuple(
            STAGE_KIND_TO_REGISTRY[item] for item in self.granted_stages
            if item in STAGE_KIND_TO_REGISTRY
        )

    @property
    def digest(self) -> str:
        """行内容摘要；读路径用它对账 ``checksum`` 列。"""

        return provider_row_digest(spec=self.spec, status=self.status,
                                   capabilities=self.capabilities)

    def grant(self, *, findings: ProbeFindings, probe_id: str, probe_checksum: str,
              actor: str) -> dict[str, Any]:
        """把一次通过的探测变成能力快照；``grants_capabilities`` 未成立时拒绝。"""

        if not findings.grants_capabilities:
            raise ValueError("能力只能来自通过的连接探测")
        if findings.observed_vendor != self.spec.vendor:
            raise ValueError("探测发现的 vendor 与登记的 vendor 不一致，不予批准")
        approved = [tool for tool in findings.tools if tool.adapter_approved]
        if not approved:
            raise ValueError("探测到的工具没有已批准的 adapter/parser 组合")
        stages = sorted({str(stage) for tool in approved for stage in tool.stages}, key=str)
        return {
            "schema": SPEC_SCHEMA_VERSION,
            "vendor": self.spec.vendor,
            "protocol": self.spec.protocol,
            "granted": stages,
            "tools": [tool.model_dump(mode="json") for tool in approved],
            "source_probe_id": probe_id,
            "probe_result_checksum": probe_checksum,
            "capability_digest": findings.capability_digest(),
            "approved_by": actor,
            "license_state": findings.license.value,
        }


@dataclass(frozen=True)
class ProviderProbeRecord:
    """``platform_eda_provider_probes`` 的一行；终态不可回退。"""

    probe_id: str
    scope: ResourceScope
    tenant_id: str
    provider_id: str
    provider_version_id: str
    state: ProbeState
    findings: ProbeFindings | None
    result_checksum: str
    capability_digest: str | None
    remote_job_id: str | None
    started_at: datetime
    finished_at: datetime | None
    created_by: str

    @property
    def terminal(self) -> bool:
        return self.state is not ProbeState.RUNNING


def probe_result_digest(findings: ProbeFindings) -> str:
    return text_bundle_digest(findings.capabilities())


def capability_digest_for(findings: ProbeFindings) -> str:
    """一次结论对应的能力摘要：通过时是工具清单，否则是失败归类。

    批准与读路径都按这个规则对账，才能验证 ``capability_digest`` 列确实是结论的
    摘要，而不是只能相信 ``result_json`` 自己；未通过的探测没有工具清单，
    拿 :meth:`ProbeFindings.capability_digest` 去比会得出假冲突。
    """

    if findings.grants_capabilities:
        return findings.capability_digest()
    failure = findings.failure.value if findings.failure is not None else "none"
    return text_bundle_digest({"failure": failure})


def provider_row_digest(
    *, spec: RemoteProviderSpec, status: ProviderStatus, capabilities: dict[str, Any],
) -> str:
    """整行（配置 + 状态 + 能力快照）的完整性摘要。

    与 ``spec.checksum`` 职责不同：后者是配置内容身份（幂等去重靠它），
    前者让读路径能验证“批准结果没被事后修改过”。批准会推进行摘要但不会改配置。
    """

    return text_bundle_digest({
        "spec": spec.payload(),
        "status": status.value,
        "capabilities": capabilities,
    })


def probe_running_placeholder() -> dict[str, Any]:
    """running 探测行的占位正文；``result_json`` 永远是个对象，不是 NULL。"""

    return {"phase": "running"}


__all__ = [
    "MAX_PROVIDER_TOOLS",
    "PROBE_DEADLINE_S",
    "PROVIDER_MODEL_ID",
    "PROVIDER_PROTOCOLS",
    "PROVIDER_STAGE_KINDS",
    "PROVIDER_VENDORS",
    "DiscoveredTool",
    "LicenseState",
    "ProbeFailure",
    "ProbeFindings",
    "ProbeState",
    "ProviderProbeRecord",
    "ProviderStatus",
    "ProviderTimeouts",
    "ProviderVersionRecord",
    "RemoteProviderSpec",
    "STAGE_KIND_TO_REGISTRY",
    "capability_digest_for",
    "probe_running_placeholder",
    "probe_result_digest",
    "provider_row_digest",
]
