"""远程 EDA Provider 的领域服务：登记、连接探测编排、能力批准与降级路径。

方案 §5.4 把四件事明确分开，本模块负责让它们在代码里真的是四条独立记录：

* **登记成功** —— :meth:`EdaProviderService.register` 只做配置校验与版本追加，
  状态落在 ``pending``、能力集为空；能登记不等于能用；
* **探测结论** —— :meth:`run_connection_test` 把 discovery 的四个分层事实落库；
  探测入口先复核端点审批是否**仍然**有效，失效时一次请求都不发、直接记 ``denied``；
* **许可可用** —— 只是 :class:`~app.verification.provider_models.LicenseState`
  这一列事实，由探测回填，批准时随能力快照一起存档；
* **仿真 PASS** —— 本服务**任何**方法都无法产生它：``ran_simulation`` 在模型层
  被钉死为 ``False``，:meth:`describe` 返回的 ``facts.simulation_passed`` 也恒为
  ``False``（红线 1/9）。

不得越过的边界：

* 能力只能来自**已终结**且**四层全通**的探测，并且必须能反查回那条探测行
  （:func:`~app.verification.provider_models.probe_result_digest` 对账）；
  测试回放通道（``transport="scripted"``）给出的结论一律拒绝批准 —— 回放不是现场；
* ``ACTIVE`` 只有一个入口（:meth:`approve`）：启停、解锁都不得把状态直接写成
  ACTIVE，恢复可用来走"重新探测 + 重新批准"；
* 桥没配置、品牌本机压根没装时走**降级路径**：商业品牌做宿主 ``PATH``/许可环境
  变量检查（不执行任何进程），如实返回 NOT_INSTALLED / LICENSE_UNAVAILABLE /
  UNSUPPORTED，绝不伪造一次成功的网络探测。
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    EndpointDeniedError,
    InvalidRequestError,
    ResourceNotFoundError,
    ToolNotInstalledError,
    UnsupportedToolError,
)
from app.observability.logging import get_logger
from app.protocols.gateway import ProtocolGateway
from app.protocols.models import EndpointApproval, ProtocolKind
from app.protocols.security import EnvSecretResolver
from app.protocols.store import ProtocolStore
from app.registry.models import EntryKind, EntryStatus, Transport
from app.registry.store import RegistryStore
from app.security.redaction import redact_text
from app.security.scope import ResourceLevel, ResourceScope
from app.tools.eda.backends import McpBridgeConfig, mcp_bridge_config
from app.tools.eda.commercial import (
    ALL_VENDOR_ADAPTERS,
    COMMERCIAL_PRODUCTS,
    probe_commercial_provider,
)
from app.tools.eda.mcp_backend import BridgeHttpTransport
from app.tools.eda.mcp_protocol import McpStreamableHttpTransport
from app.tools.eda.remote_adapter import (
    McpBridgeAdapter,
    ProviderContext,
    RemoteEDAAdapter,
)
from app.verification.provider_models import (
    ProbeFailure,
    ProbeFindings,
    ProbeState,
    ProviderProbeRecord,
    ProviderStatus,
    ProviderVersionRecord,
    RemoteProviderSpec,
    capability_digest_for,
    probe_result_digest,
)
from app.verification.provider_store import EdaProviderStore
from app.workflow.unified.models import StageKind

logger = get_logger("verification.provider_service")

#: 允许作为批准依据的探测通道。``scripted`` 是测试夹具回放，永远进不了生产批准。
GRANTABLE_TRANSPORTS: frozenset[str] = frozenset({"http", "mcp", "local"})

#: 一次探测结论的来源，随响应回显，避免把降级结果读成真实网络结论。
SOURCE_BRIDGE = "bridge"
SOURCE_LOCAL = "local"
SOURCE_REFUSED = "refused"
SOURCE_REPLAY = "replayed"
SOURCE_ERROR = "error"

#: 后台派发：``start_connection_test`` 先把 running 行落库，再把真实网络交给它。
ProbeDispatcher = Callable[[Callable[[], None]], None]
AdapterFactory = Callable[[ProviderVersionRecord], McpBridgeAdapter | None]
LocalProbe = Callable[[str], ProbeFindings]

#: 状态机：``ACTIVE`` 不在任何手工迁移的目标集合里（只能由 approve 设置）。
ALLOWED_TRANSITIONS: dict[ProviderStatus, frozenset[ProviderStatus]] = {
    ProviderStatus.PENDING: frozenset({ProviderStatus.BLOCKED, ProviderStatus.DISABLED,
                                        ProviderStatus.ARCHIVED}),
    ProviderStatus.ACTIVE: frozenset({ProviderStatus.BLOCKED, ProviderStatus.DISABLED,
                                      ProviderStatus.ARCHIVED}),
    ProviderStatus.BLOCKED: frozenset({ProviderStatus.DISABLED, ProviderStatus.ARCHIVED}),
    ProviderStatus.DISABLED: frozenset({ProviderStatus.ARCHIVED}),
    ProviderStatus.ARCHIVED: frozenset(),
}

#: ``describe`` 回显的连接探测条数上限（API 侧不做分页，只给最近几次）。
PROBE_WINDOW = 5


def inline_dispatcher(task: Callable[[], None]) -> None:
    """默认派发器：同步执行。测试与 worker 需要确定性时用它。"""

    task()


def bridge_adapter_factory(
    record: ProviderVersionRecord,
    *,
    env: Mapping[str, str] | None = None,
    approval: EndpointApproval | None = None,
) -> McpBridgeAdapter | None:
    """Build the adapter for the approved provider version and endpoint.

    ``http`` uses the CDA JSON operation bridge. ``mcp`` uses standard MCP
    Streamable HTTP and the fixed ``chipdesign_eda_*`` tool contract. RPC has
    no wire adapter yet. Endpoint approval remains bound to the exact provider
    endpoint and scope; no request can override the target.
    """

    environ = os.environ if env is None else env
    spec = record.spec
    if spec.protocol not in {"mcp", "http"}:
        return None
    if approval is not None:
        if (approval.endpoint_id != spec.endpoint_id or approval.target.uri != spec.endpoint
                or approval.protocol.value != spec.protocol or not approval.scope.covers(record.scope)
                or not approval.active(now=datetime.now(UTC))):
            raise EndpointDeniedError("Provider 版本与当前端点审批不一致或审批失效")
        bridge = McpBridgeConfig(
            endpoint_id=spec.endpoint_id, uri=spec.endpoint,
            allowed_hosts=approval.host_allowlist or (approval.target.host,),
            allow_private=approval.allow_private, secret_ref=spec.secret_ref,
        )
    else:
        bridge = mcp_bridge_config(environ)
        if (bridge is None or bridge.endpoint_id != spec.endpoint_id
                or bridge.uri != spec.endpoint or spec.protocol != "mcp"):
            return None
    try:
        http_transport = BridgeHttpTransport(bridge)
    except (EndpointDeniedError, UnsupportedToolError, ValueError):
        # 有审批的数据库配置遭出站策略拒绝，不得改报“宿主工具缺失”。
        if approval is not None:
            raise
        return None
    is_mcp = spec.protocol == "mcp"
    transport = McpStreamableHttpTransport(http_transport) if is_mcp else http_transport
    transport_label = "mcp" if is_mcp else "http"
    adapter_type = ALL_VENDOR_ADAPTERS.get(spec.vendor, McpBridgeAdapter)
    return adapter_type(
        ProtocolGateway(secrets=EnvSecretResolver(environ)), transport,
        secret_ref=spec.secret_ref or bridge.secret_ref,
        transport_label=transport_label,
    )


@dataclass(frozen=True)
class ProbeOutcome:
    """一次探测编排的结果；``source`` 说明这个结论是怎么来的。"""

    probe: ProviderProbeRecord
    source: str
    detail: str = ""

    def payload(self) -> dict[str, object]:
        return {
            "probe_id": self.probe.probe_id,
            "state": self.probe.state.value,
            "source": self.source,
            "detail": self.detail,
        }


class EdaProviderService:
    def __init__(
        self,
        store: EdaProviderStore,
        *,
        protocols: ProtocolStore,
        registry: RegistryStore,
        adapters: AdapterFactory | None = None,
        local_probe: LocalProbe | None = None,
        dispatcher: ProbeDispatcher | None = None,
        grantable_transports: frozenset[str] = GRANTABLE_TRANSPORTS,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._store = store
        self._protocols = protocols
        self._registry = registry
        self._env = env
        self._adapters: AdapterFactory = adapters or self._default_adapters
        self._local_probe: LocalProbe = local_probe or probe_commercial_provider
        self._dispatcher: ProbeDispatcher = dispatcher or inline_dispatcher
        self._grantable = frozenset(grantable_transports)

    def _default_adapters(self, record: ProviderVersionRecord) -> McpBridgeAdapter | None:
        approval = self.require_endpoint(
            scope=record.scope, spec=record.spec, now=datetime.now(UTC),
        )
        return bridge_adapter_factory(record, env=self._env, approval=approval)

    # ---------------------------------------------------------------- 读取

    def get_version(
        self, *, scope: ResourceScope, provider_version_id: str
    ) -> ProviderVersionRecord:
        return self._store.require_version(scope=scope, provider_version_id=provider_version_id)

    def list_versions(
        self,
        *,
        scope: ResourceScope,
        tenant_id: str,
        provider_id: str | None = None,
        status: ProviderStatus | None = None,
        limit: int = 50,
    ) -> tuple[ProviderVersionRecord, ...]:
        return self._store.list_versions(
            scope=scope, tenant_id=tenant_id, provider_id=provider_id,
            status=status, limit=limit,
        )

    def latest_version(
        self, *, scope: ResourceScope, tenant_id: str, provider_id: str
    ) -> ProviderVersionRecord | None:
        """取某 provider 当前版本号最大的那一行；没登记过就是 ``None``，不猜。"""

        rows = self._store.list_versions(
            scope=scope, tenant_id=tenant_id, provider_id=provider_id, limit=1
        )
        return rows[0] if rows else None

    def list_probes(
        self, *, scope: ResourceScope, provider_id: str, provider_version_id: str | None = None,
        limit: int = PROBE_WINDOW,
    ) -> tuple[ProviderProbeRecord, ...]:
        return self._store.list_probes(
            scope=scope, provider_id=provider_id,
            provider_version_id=provider_version_id, limit=limit,
        )

    def get_probe(
        self, *, scope: ResourceScope, probe_id: str, now: datetime | None = None
    ) -> ProviderProbeRecord:
        """轮询入口：先收割超期 running 行，再读结论。

        "进行中"必须是有人真的在跑；进程崩在半路的探测不能永远显示 running。
        """

        self._store.reap_stale_probes(scope=scope, now=now or datetime.now(UTC))
        probe = self._store.get_probe(scope=scope, probe_id=probe_id)
        if probe is None:
            raise ResourceNotFoundError("provider 探测不存在", probe_id=probe_id)
        return probe

    def describe(
        self, *, scope: ResourceScope, provider_version_id: str
    ) -> dict[str, object]:
        """给 API 的投影：把"四个不同事实"显式摊开，前端无法把它们读成同一件事。"""

        record = self._store.require_version(
            scope=scope, provider_version_id=provider_version_id
        )
        probes = self._store.list_probes(
            scope=scope, provider_id=record.provider_id,
            provider_version_id=provider_version_id, limit=PROBE_WINDOW,
        )
        latest = probes[0] if probes else None
        findings = latest.findings if latest is not None else None
        return {
            "provider_version_id": record.provider_version_id,
            "provider_id": record.provider_id,
            "tenant_id": record.tenant_id,
            "version": record.version,
            "status": record.status.value,
            "spec": record.spec.payload(),
            "granted_stages": [str(item) for item in record.granted_stages],
            "tools": [tool.identity() for tool in record.granted_tools],
            "approved_adapters": [list(item) for item in record.approved_adapters()],
            "source_probe_id": record.source_probe_id,
            "capability_digest": record.capability_digest,
            "license_state": record.capabilities.get("license_state"),
            "created_by": record.created_by,
            "created_at": record.created_at.isoformat(),
            "connection": None if latest is None else probe_view(latest),
            "probe_count": len(probes),
            "facts": {
                "registered": True,
                "probe_passed": latest is not None and latest.state is ProbeState.PASSED,
                "license_available": findings is not None and findings.license.value == "available",
                "simulation_passed": False,
            },
        }

    # ---------------------------------------------------------------- 写入

    def register(
        self,
        *,
        scope: ResourceScope,
        tenant_id: str,
        provider_id: str,
        spec: RemoteProviderSpec,
        actor: str,
        now: datetime,
    ) -> tuple[ProviderVersionRecord, bool]:
        """登记一个 provider 版本；成功只意味着"这样一份配置被接受了"。"""

        self.require_registry_entry(
            scope=scope, tenant_id=tenant_id, provider_id=provider_id, spec=spec
        )
        self.require_endpoint(scope=scope, spec=spec, now=now)
        return self._store.register_version(
            scope=scope, tenant_id=tenant_id, provider_id=provider_id,
            spec=spec, actor=actor, now=now,
        )

    def start_connection_test(
        self,
        *,
        scope: ResourceScope,
        tenant_id: str,
        provider_id: str,
        provider_version_id: str,
        actor: str,
        now: datetime | None = None,
    ) -> ProviderProbeRecord:
        """写入 running 行并派发真实探测；API 因此可以立刻返回 202。"""

        moment = now or datetime.now(UTC)
        record = self._store.require_version(
            scope=scope, provider_version_id=provider_version_id
        )
        if record.tenant_id != tenant_id or record.provider_id != provider_id:
            # 跨 provider 取别人的版本：与不存在给同一个 404，不泄漏存在性。
            raise ResourceNotFoundError(
                "EDA Provider 版本不存在", provider_version_id=provider_version_id
            )
        if record.status in {ProviderStatus.DISABLED, ProviderStatus.ARCHIVED}:
            raise ConflictError(
                "已停用或已归档的 provider 版本不再探测",
                provider_version_id=provider_version_id, status=record.status.value,
            )
        probe = self._store.start_probe(
            scope=scope, tenant_id=tenant_id, provider_id=provider_id,
            provider_version_id=provider_version_id, actor=actor, now=moment,
        )

        def runner() -> None:
            try:
                self.run_connection_test(scope=scope, probe_id=probe.probe_id, now=moment)
            except Exception as exc:  # noqa: BLE001 - 后台线程不许把异常抛给调用方
                logger.error(
                    "provider 连接探测执行失败",
                    extra={"run_id": probe.probe_id, "provider_id": provider_id,
                           "error_type": type(exc).__name__},
                )
                self._salvage(scope=scope, probe=probe, exc=exc)

        self._dispatcher(runner)
        return probe

    def run_connection_test(
        self,
        *,
        scope: ResourceScope,
        probe_id: str,
        now: datetime | None = None,
    ) -> ProbeOutcome:
        """执行（或幂等重放）一条探测，并把结论终结落库。"""

        moment = now or datetime.now(UTC)
        probe = self._store.get_probe(scope=scope, probe_id=probe_id)
        if probe is None:
            raise ResourceNotFoundError("provider 探测不存在", probe_id=probe_id)
        if probe.terminal:
            return ProbeOutcome(
                probe=probe, source=SOURCE_REPLAY,
                detail="该探测已有终态结论，不重复发起",
            )
        record = self._store.require_version(
            scope=scope, provider_version_id=probe.provider_version_id
        )
        try:
            findings, source, detail = self._collect(record, scope=scope, now=moment)
        except Exception as exc:  # noqa: BLE001 - 探测异常必须落库，不许把 running 留着
            logger.error(
                "provider 连接探测抛出异常",
                extra={"run_id": probe_id, "provider_id": record.provider_id,
                       "error_type": type(exc).__name__},
            )
            findings = self._unknown_findings(exc)
            source, detail = SOURCE_ERROR, findings.detail
        finished, _ = self._store.finish_probe(
            scope=scope, probe_id=probe_id, findings=findings, now=moment
        )
        logger.info(
            "provider 连接探测收口",
            extra={"run_id": probe_id, "provider_id": record.provider_id,
                   "vendor": record.spec.vendor, "state": finished.state.value,
                   "source": source, "failure": (
                       None if findings.failure is None else findings.failure.value),
                   "transport": findings.transport},
        )
        return ProbeOutcome(probe=finished, source=source, detail=detail)

    def approve(
        self,
        *,
        scope: ResourceScope,
        provider_version_id: str,
        probe_id: str,
        actor: str,
        now: datetime,
    ) -> ProviderVersionRecord:
        """管理员批准：唯一能把 provider 推进到 ACTIVE 的入口。"""

        record = self._store.require_version(
            scope=scope, provider_version_id=provider_version_id
        )
        if record.status is ProviderStatus.ARCHIVED:
            raise ConflictError("已归档的 provider 版本不能重新批准")
        probe = self._store.get_probe(scope=scope, probe_id=probe_id)
        if probe is None or probe.provider_version_id != provider_version_id:
            # 探测必须真的属于这个版本：别人的通过结论顶替不了本版本的批准。
            raise ResourceNotFoundError("provider 探测不存在", probe_id=probe_id)
        if not probe.terminal or probe.findings is None:
            raise ConflictError("探测尚未终结，不能批准能力", state=probe.state.value)
        findings = probe.findings
        if probe_result_digest(findings) != probe.result_checksum:
            raise ArtifactIntegrityError("探测结论与落库摘要不一致，拒绝批准")
        if probe.capability_digest != capability_digest_for(findings):
            raise ArtifactIntegrityError("能力摘要与探测结论不一致，拒绝批准")
        if probe.state is not ProbeState.PASSED or not findings.grants_capabilities:
            raise ConflictError(
                "只有四层全通且发现工具的探测才能批准能力",
                state=probe.state.value, transport=findings.transport,
            )
        if findings.transport not in self._grantable:
            raise ConflictError(
                "该结论来自非现场通道，不能作为批准依据", transport=findings.transport
            )
        # 批准时再核一次端点：审批可能在探测之后被撤销或过期。
        self.require_endpoint(scope=scope, spec=record.spec, now=now)
        if record.status is ProviderStatus.ACTIVE and record.source_probe_id == probe_id:
            return record
        return self._store.set_status(
            scope=scope, provider_version_id=provider_version_id,
            expected_status=record.status, status=ProviderStatus.ACTIVE,
            findings=findings, probe=probe, actor=actor, now=now,
        )

    def transition(
        self,
        *,
        scope: ResourceScope,
        provider_version_id: str,
        status: ProviderStatus,
        actor: str,
        now: datetime,
        expected_status: ProviderStatus | None = None,
    ) -> ProviderVersionRecord:
        """手工启停/归档；``ACTIVE`` 被排除在外（那是批准的结果，不是开关）。"""

        if status is ProviderStatus.ACTIVE:
            raise InvalidRequestError("ACTIVE 只能由批准的探测结论设置")
        record = self._store.require_version(
            scope=scope, provider_version_id=provider_version_id
        )
        current = expected_status or record.status
        if record.status is not current:
            raise ConflictError(
                "provider 状态已被他人修改",
                expected_status=current.value, actual_status=record.status.value,
            )
        if status not in ALLOWED_TRANSITIONS[record.status]:
            raise ConflictError(
                "不允许的 provider 状态迁移",
                from_status=record.status.value, to_status=status.value,
            )
        return self._store.set_status(
            scope=scope, provider_version_id=provider_version_id,
            expected_status=current, status=status, actor=actor, now=now,
        )

    def require_bindable(
        self,
        *,
        scope: ResourceScope,
        provider_version_id: str,
        stage: StageKind,
        now: datetime,
    ) -> ProviderVersionRecord:
        """给 Plan/派发用：绑定前复核状态、阶段能力、adapter 白名单与端点有效性。"""

        record = self._store.require_version(
            scope=scope, provider_version_id=provider_version_id
        )
        if record.status is not ProviderStatus.ACTIVE:
            raise ConflictError(
                "provider 未处于可用状态，不能用于新的执行",
                provider_version_id=provider_version_id, status=record.status.value,
            )
        if not record.supports(stage):
            raise ConflictError(
                "provider 未批准该阶段能力", provider_version_id=provider_version_id,
                stage=str(stage), granted=[str(item) for item in record.granted_stages],
            )
        if not record.approved_adapters():
            raise ConflictError(
                "已批准能力里没有仍在 adapter 白名单内的组合",
                provider_version_id=provider_version_id,
            )
        self.require_endpoint(scope=scope, spec=record.spec, now=now)
        return record

    def execution_context(
        self, *, scope: ResourceScope, provider_version_id: str, stage: StageKind,
        now: datetime,
    ) -> tuple[ProviderVersionRecord, ProviderContext, RemoteEDAAdapter]:
        """执行侧一次拿全：绑定复核、调用上下文、适配器。

        与探测不同，执行**不接受降级**：没有桥就是不能远程执行，宁可拒绝也不能
        把“本地没这个工具”写成一次远程提交的结果。
        """

        # Runs execute in workspace scope, while provider registrations and their
        # endpoint approvals are project resources. Resolve the immutable pinned
        # version in its owning scope; authorization for the workspace Run was
        # already enforced when the Run and plan were submitted.
        provider_scope = (
            ResourceScope.project_scope(scope.tenant, scope.project)
            if scope.level is ResourceLevel.WORKSPACE and scope.project is not None
            else scope
        )
        record = self.require_bindable(
            scope=provider_scope, provider_version_id=provider_version_id,
            stage=stage, now=now,
        )
        approval = self.require_endpoint(scope=provider_scope, spec=record.spec, now=now)
        adapter = self._adapters(record)
        if adapter is None:
            raise ConflictError(
                "当前部署没有可用的 EDA 桥，不能发起远程执行",
                provider_version_id=provider_version_id,
            )
        ctx = ProviderContext(
            tenant_id=record.tenant_id, provider_id=record.provider_id,
            provider_version_id=record.provider_version_id, spec=record.spec,
            approval=approval, protocol=ProtocolKind(record.spec.protocol),
        )
        return record, ctx, adapter

    # ------------------------------------------------------------ 治理校验

    def require_endpoint(
        self, *, scope: ResourceScope, spec: RemoteProviderSpec, now: datetime
    ) -> EndpointApproval:
        """provider 的目标必须是本作用域内**当前有效**的已审批端点。"""

        approval = self._protocols.get_endpoint(scope=scope, endpoint_id=spec.endpoint_id)
        if approval is None:
            raise InvalidRequestError(
                "endpoint 未在本作用域内审批，拒绝使用该 provider",
                endpoint_id=spec.endpoint_id,
            )
        if approval.protocol.value != spec.protocol:
            raise InvalidRequestError(
                "provider 协议与端点审批不一致",
                endpoint_id=spec.endpoint_id,
                approved=approval.protocol.value, requested=spec.protocol,
            )
        if approval.target.uri != spec.endpoint:
            raise InvalidRequestError("endpoint 必须逐字等于审批目标 URI")
        if not approval.active(now=now):
            raise ConflictError(
                "端点审批未生效或已过期", endpoint_id=spec.endpoint_id,
                state=approval.state.value,
            )
        return approval

    def require_registry_entry(
        self, *, scope: ResourceScope, tenant_id: str, provider_id: str,
        spec: RemoteProviderSpec,
    ) -> None:
        """provider 必须先作为**已启用**的注册条目存在，且传输方式与实际协议一致。"""

        candidate = self._registry.get(tenant=tenant_id, entry_id=provider_id, scope=scope)
        if candidate is None:
            raise ConflictError(
                "provider 必须先作为注册条目登记（团队级或项目级）", provider_id=provider_id
            )
        entry = candidate.entry
        if entry.kind is not EntryKind.TOOL:
            raise InvalidRequestError(
                "只有 tool 类注册条目能作为 EDA provider", provider_id=provider_id,
                kind=entry.kind.value,
            )
        if entry.transport is not Transport(spec.protocol):
            raise InvalidRequestError(
                "注册条目的传输方式与 provider 协议不一致",
                provider_id=provider_id, transport=entry.transport.value,
                protocol=spec.protocol,
            )
        if entry.status is not EntryStatus.ENABLED:
            raise ConflictError(
                "注册条目已停用，provider 不能启用",
                provider_id=provider_id, status=entry.status.value,
            )

    # ---------------------------------------------------------------- 内部

    def _collect(
        self, record: ProviderVersionRecord, *, scope: ResourceScope, now: datetime
    ) -> tuple[ProbeFindings, str, str]:
        spec = record.spec
        try:
            approval = self.require_endpoint(scope=scope, spec=spec, now=now)
        except (ConflictError, InvalidRequestError) as exc:
            detail = _clip(redact_text(str(exc)))
            return self._refused_findings(detail), SOURCE_REFUSED, detail
        adapter = self._adapters(record)
        if adapter is None:
            findings = self._degraded_findings(spec.vendor)
            return findings, SOURCE_LOCAL, "当前部署没有可达的 EDA 桥，只做了本地检查"
        ctx = ProviderContext(
            tenant_id=record.tenant_id, provider_id=record.provider_id,
            provider_version_id=record.provider_version_id, spec=spec,
            approval=approval, protocol=ProtocolKind(spec.protocol),
        )
        outcome = adapter.discover(ctx)
        return outcome.findings, SOURCE_BRIDGE, outcome.status.value

    def _degraded_findings(self, vendor: str) -> ProbeFindings:
        """桥不可用时的如实降级：商业品牌查本机，其余品牌直接说不支持。"""

        if vendor in COMMERCIAL_PRODUCTS:
            return self._local_probe(vendor)
        return ProbeFindings(
            reachable=False, protocol_ok=False, auth_ok=False,
            failure=ProbeFailure.UNSUPPORTED,
            detail="未配置外部 EDA 桥端点（CDA_MCP_ENDPOINT_ID/CDA_MCP_ENDPOINT_URI），"
                   f"且 {vendor} 没有本地检查目录，无法探测",
            transport="local",
        )

    def _refused_findings(self, detail: str) -> ProbeFindings:
        return ProbeFindings(
            reachable=False, protocol_ok=False, auth_ok=False,
            failure=ProbeFailure.DENIED, detail=detail, transport="local",
        )

    def _unknown_findings(self, exc: BaseException) -> ProbeFindings:
        return ProbeFindings(
            reachable=False, protocol_ok=False, auth_ok=False,
            failure=_failure_for(exc),
            detail=f"连接探测异常（{type(exc).__name__}），请检查 Provider 配置和执行环境",
            transport="local",
        )

    def _salvage(
        self, *, scope: ResourceScope, probe: ProviderProbeRecord, exc: BaseException
    ) -> None:
        """尽力把 running 行写成"未知"；写不进去就交给超期收割判 lost。"""

        try:
            self._store.finish_probe(
                scope=scope, probe_id=probe.probe_id,
                findings=self._unknown_findings(exc), now=datetime.now(UTC),
            )
        except Exception as storage_error:  # noqa: BLE001 - 存储本身故障时不能再抛
            logger.error(
                "provider 探测收尾写入失败，将按超期判为 lost",
                extra={"run_id": probe.probe_id, "provider_id": probe.provider_id,
                       "error_type": type(storage_error).__name__},
            )


def _failure_for(exc: BaseException) -> ProbeFailure:
    """把编排层异常归到既有归类；分不出来就是 UNCERTAIN，不编造成因。"""

    if isinstance(exc, TimeoutError):
        return ProbeFailure.TIMEOUT
    if isinstance(exc, EndpointDeniedError):
        return ProbeFailure.DENIED
    if isinstance(exc, ToolNotInstalledError):
        return ProbeFailure.NOT_INSTALLED
    if isinstance(exc, UnsupportedToolError):
        return ProbeFailure.UNSUPPORTED
    if isinstance(exc, ConnectionError):
        return ProbeFailure.UNREACHABLE
    return ProbeFailure.UNCERTAIN


def probe_view(probe: ProviderProbeRecord) -> dict[str, object]:
    """一条探测行 → API 投影；结论只来自落库正文，不补任何默认值。"""

    findings = probe.findings
    return {
        "probe_id": probe.probe_id,
        "state": probe.state.value,
        "started_at": probe.started_at.isoformat(),
        "finished_at": None if probe.finished_at is None else probe.finished_at.isoformat(),
        "created_by": probe.created_by,
        "remote_job_id": probe.remote_job_id,
        "capability_digest": probe.capability_digest,
        "findings": None if findings is None else findings.capabilities(),
    }


def _clip(value: str) -> str:
    return value if len(value) <= 500 else value[:497] + "..."


__all__ = [
    "ALLOWED_TRANSITIONS",
    "GRANTABLE_TRANSPORTS",
    "PROBE_WINDOW",
    "SOURCE_BRIDGE",
    "SOURCE_ERROR",
    "SOURCE_LOCAL",
    "SOURCE_REFUSED",
    "SOURCE_REPLAY",
    "AdapterFactory",
    "EdaProviderService",
    "LocalProbe",
    "ProbeDispatcher",
    "ProbeOutcome",
    "bridge_adapter_factory",
    "inline_dispatcher",
    "probe_view",
]
