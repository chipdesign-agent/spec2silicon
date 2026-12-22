"""P4-4：Provider 生命周期编排 —— 登记、探测、许可、批准是四件互不顶替的事。

存储层（CAS/唯一键/终态不可回退的 SQL）在
``tests/integration/test_eda_providers_mysql.py`` 用真实 MySQL 覆盖；这里盯的是
**服务层不许越过的线**（方案 §5.4）：

* 登记只写配置，能力恒为空；端点审批失效或注册条目停用都挡在写入之前；
* 探测入口先复核端点审批，失效时**一次请求都不发**，直接落 ``denied``；
* 桥没配置时走降级路径：商业品牌做宿主检查并如实给 NOT_INSTALLED，绝不伪造成功；
* 批准只接受"已终结 + 四层全通 + 现场通道"的探测，并且必须能反查回那条探测行；
  回放（``scripted``）结论不能当生产批准依据；
* ``ACTIVE`` 没有手工开关；探测再怎么写，``facts.simulation_passed`` 恒为 False。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    EndpointDeniedError,
    InvalidRequestError,
    ResourceNotFoundError,
    ToolNotInstalledError,
    UnsupportedToolError,
)
from app.models.rtl_bundle import text_bundle_digest
from app.protocols.models import (
    EndpointApproval,
    EndpointState,
    EndpointTarget,
    ProtocolKind,
)
from app.registry.models import (
    Ecosystem,
    EntryKind,
    EntryStatus,
    HealthRecord,
    RegistryCandidate,
    RegistryEntry,
    RegistryRevision,
    SourceKind,
    Transport,
)
from app.security.scope import ResourceScope
from app.tools.eda.remote_adapter import AdapterStatus, DiscoverResult, ProviderContext
from app.verification.provider_models import (
    PROBE_DEADLINE_S,
    DiscoveredTool,
    LicenseState,
    ProbeFailure,
    ProbeFindings,
    ProbeState,
    ProviderProbeRecord,
    ProviderStatus,
    ProviderVersionRecord,
    RemoteProviderSpec,
    capability_digest_for,
    probe_running_placeholder,
    provider_row_digest,
)
from app.verification.provider_service import (
    SOURCE_BRIDGE,
    SOURCE_LOCAL,
    SOURCE_REFUSED,
    SOURCE_REPLAY,
    EdaProviderService,
    bridge_adapter_factory,
)
from app.workflow.unified.models import StageKind

TENANT = "acme"
ACTOR = "user:alice"
PROVIDER_ID = "eda-acme"
ENDPOINT_ID = "acme-eda"
URI = "https://eda.example.com:443/bridge"
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
SCOPE = ResourceScope.tenant_scope(TENANT)
#: 区分“没传”与“传了 None”（后者意味着端点/注册条目不存在）。
_UNSET = object()


# --------------------------------------------------------------------- 夹具


def approval(
    *, state: EndpointState = EndpointState.APPROVED, expires: datetime | None = None,
) -> EndpointApproval:
    return EndpointApproval(
        endpoint_id=ENDPOINT_ID, protocol=ProtocolKind.MCP, scope=SCOPE,
        target=EndpointTarget(scheme="https", host="eda.example.com", port=443, path="/bridge"),
        state=state, requested_by=ACTOR, approved_by="user:bob", approved_at=NOW,
        expires_at=expires, note="测试端点", created_at=NOW, updated_at=NOW,
    )


def make_spec(vendor: str = "vcs", **overrides: object) -> RemoteProviderSpec:
    base: dict[str, object] = {
        "vendor": vendor, "protocol": "mcp", "adapter_version": "bridge-1",
        "endpoint_id": ENDPOINT_ID, "endpoint": URI, "secret_ref": "eda-bridge",
    }
    base.update(overrides)
    return RemoteProviderSpec.model_validate(base)


def tool(
    name: str = "vcs", *, adapter: str = "cocotb", parser: str = "results-xml",
    stages: tuple[str, ...] = ("simulation",),
) -> DiscoveredTool:
    return DiscoveredTool(
        name=name, version="U-2023.03", adapter=adapter, parser=parser, stages=stages,
        native_report="results.xml", license_state=LicenseState.AVAILABLE,
    )


def findings(
    *, vendor: str = "vcs", transport: str = "http", tools: tuple[DiscoveredTool, ...] | None = None,
    **overrides: object,
) -> ProbeFindings:
    payload: dict[str, object] = {
        "reachable": True, "protocol_ok": True, "auth_ok": True,
        "license": LicenseState.AVAILABLE, "observed_vendor": vendor,
        "protocol_version": "1",
        "tools": list(tools) if tools is not None else [tool(vendor)],
        "detail": "discovery 完成", "transport": transport,
    }
    payload.update(overrides)
    return ProbeFindings.model_validate(payload)


class FakeProtocols:
    def __init__(self, value: EndpointApproval | None) -> None:
        self.value = value
        self.calls: list[str] = []

    def get_endpoint(self, *, scope: ResourceScope, endpoint_id: str) -> EndpointApproval | None:
        self.calls.append(endpoint_id)
        if self.value is None or self.value.endpoint_id != endpoint_id:
            return None
        if not self.value.scope.covers(scope):
            return None
        return self.value


class FakeRegistry:
    def __init__(self, candidate: RegistryCandidate | None) -> None:
        self.candidate = candidate

    def get(
        self, *, tenant: str, entry_id: str, scope: ResourceScope | None = None,
        revision: int | None = None,
    ) -> RegistryCandidate | None:
        del tenant, scope, revision
        if self.candidate is None or self.candidate.entry_id != entry_id:
            return None
        return self.candidate


class FakeProviderStore:
    """只满足服务层编排需要；SQL 层的唯一键/CAS 交给 MySQL 集成用例。"""

    def __init__(self) -> None:
        self.versions: dict[str, ProviderVersionRecord] = {}
        self.probes: dict[str, ProviderProbeRecord] = {}
        self.status_calls: list[dict[str, object]] = []
        self.reap_calls = 0

    # ---- 读取

    def require_version(self, *, scope: ResourceScope, provider_version_id: str):
        del scope
        record = self.versions.get(provider_version_id)
        if record is None:
            raise ResourceNotFoundError("EDA Provider 版本不存在")
        return record

    def get_probe(self, *, scope: ResourceScope, probe_id: str):
        del scope
        return self.probes.get(probe_id)

    def list_probes(
        self, *, scope: ResourceScope, provider_id: str,
        provider_version_id: str | None = None, limit: int = 20,
    ) -> tuple[ProviderProbeRecord, ...]:
        del scope
        rows = [
            item for item in self.probes.values()
            if item.provider_id == provider_id
            and (provider_version_id is None or item.provider_version_id == provider_version_id)
        ]
        rows.sort(key=lambda item: item.started_at, reverse=True)
        return tuple(rows[:limit])

    def list_versions(self, **kwargs: object) -> tuple[ProviderVersionRecord, ...]:
        del kwargs
        rows = sorted(self.versions.values(), key=lambda item: item.version, reverse=True)
        return tuple(rows)

    # ---- 写入

    def register_version(
        self, *, scope: ResourceScope, tenant_id: str, provider_id: str,
        spec: RemoteProviderSpec, actor: str, now: datetime,
    ) -> tuple[ProviderVersionRecord, bool]:
        latest = max(
            (item for item in self.versions.values() if item.provider_id == provider_id),
            key=lambda item: item.version, default=None,
        )
        if latest is not None and latest.spec.checksum == spec.checksum:
            return latest, False
        record = ProviderVersionRecord(
            provider_version_id=f"pv-{provider_id}-{(1 if latest is None else latest.version + 1)}",
            tenant_id=tenant_id, provider_id=provider_id, scope=scope,
            version=1 if latest is None else latest.version + 1, spec=spec,
            status=ProviderStatus.PENDING,
            capabilities={
                "schema": 1, "endpoint_id": spec.endpoint_id, "notes": spec.notes,
                "granted": [], "tools": [], "source_probe_id": None,
                "capability_digest": None, "approved_by": None, "license_state": None,
            },
            checksum="", created_by=actor, created_at=now,
        )
        record = replace(
            record,
            checksum=provider_row_digest(
                spec=spec, status=ProviderStatus.PENDING, capabilities=record.capabilities
            ),
        )
        self.versions[record.provider_version_id] = record
        return record, True

    def start_probe(
        self, *, scope: ResourceScope, tenant_id: str, provider_id: str,
        provider_version_id: str, actor: str, now: datetime,
    ) -> ProviderProbeRecord:
        probe = ProviderProbeRecord(
            probe_id=f"probe-{len(self.probes) + 1}", scope=scope, tenant_id=tenant_id,
            provider_id=provider_id, provider_version_id=provider_version_id,
            state=ProbeState.RUNNING, findings=None,
            result_checksum=text_bundle_digest(probe_running_placeholder()),
            capability_digest=None, remote_job_id=None, started_at=now,
            finished_at=None, created_by=actor,
        )
        self.probes[probe.probe_id] = probe
        return probe

    def finish_probe(
        self, *, scope: ResourceScope, probe_id: str, findings: ProbeFindings | None = None,
        failure: ProbeFailure | None = None, remote_job_id: str | None = None,
        now: datetime | None = None,
    ) -> tuple[ProviderProbeRecord, bool]:
        del scope
        probe = self.probes.get(probe_id)
        if probe is None:
            raise ResourceNotFoundError("provider 探测不存在")
        if probe.terminal:
            return probe, False
        assert findings is not None and failure is None
        state = ProbeState.PASSED if findings.grants_capabilities else ProbeState.FAILED
        stored = replace(
            probe, state=state, findings=findings,
            result_checksum=text_bundle_digest(findings.capabilities()),
            capability_digest=capability_digest_for(findings),
            remote_job_id=remote_job_id, finished_at=now or NOW,
        )
        self.probes[probe_id] = stored
        return stored, True

    def set_status(
        self, *, scope: ResourceScope, provider_version_id: str,
        expected_status: ProviderStatus, status: ProviderStatus, now: datetime,
        actor: str = "", findings: ProbeFindings | None = None,
        probe: ProviderProbeRecord | None = None,
    ) -> ProviderVersionRecord:
        del scope, now
        record = self.require_version(provider_version_id=provider_version_id, scope=SCOPE)
        if record.status is not expected_status:
            raise ConflictError("provider 状态已被他人修改")
        capabilities = dict(record.capabilities)
        if findings is not None and probe is not None:
            capabilities = record.grant(
                findings=findings, probe_id=probe.probe_id,
                probe_checksum=probe.result_checksum, actor=actor,
            )
            capabilities["endpoint_id"] = record.spec.endpoint_id
        updated = replace(
            record, status=status, capabilities=capabilities,
            checksum=provider_row_digest(spec=record.spec, status=status, capabilities=capabilities),
        )
        self.versions[provider_version_id] = updated
        self.status_calls.append({"from": record.status.value, "to": status.value,
                                  "probe_id": None if probe is None else probe.probe_id})
        return updated

    def reap_stale_probes(
        self, *, scope: ResourceScope, now: datetime, deadline_s: int = PROBE_DEADLINE_S,
    ) -> int:
        del scope
        self.reap_calls += 1
        stale = [
            item for item in self.probes.values()
            if not item.terminal and item.started_at <= now - timedelta(seconds=deadline_s)
        ]
        lost = ProbeFindings(
            reachable=True, protocol_ok=False, auth_ok=False, failure=ProbeFailure.LOST,
            detail="探测进程未在期限内给出结论，按未知处理",
        )
        for item in stale:
            self.probes[item.probe_id] = replace(
                item, state=ProbeState.FAILED, findings=lost,
                result_checksum=text_bundle_digest(lost.capabilities()),
                capability_digest=capability_digest_for(lost), finished_at=now,
            )
        return len(stale)


class StubAdapter:
    """只做"桥会给出什么"的桩；真实桥在 test_remote_adapter.py 里覆盖。"""

    def __init__(
        self, result: DiscoverResult | None = None, *, raises: BaseException | None = None,
    ) -> None:
        self.result = result
        self.raises = raises
        self.contexts: list[object] = []

    def discover(self, ctx: ProviderContext) -> DiscoverResult:
        self.contexts.append(ctx)
        if self.raises is not None:
            raise self.raises
        assert self.result is not None
        return self.result


def candidate(
    *, kind: EntryKind = EntryKind.TOOL, transport: Transport = Transport.MCP,
    status: EntryStatus = EntryStatus.ENABLED,
) -> RegistryCandidate:
    entry = RegistryEntry(
        entry_id=PROVIDER_ID, kind=kind, source_kind=SourceKind.COMMERCIAL,
        ecosystem=Ecosystem.GENERIC, transport=transport, scope=SCOPE,
        display_name="Acme EDA Bridge", created_by=ACTOR, status=status,
        created_at=NOW, updated_at=NOW,
    )
    return RegistryCandidate(
        entry=entry,
        revision=RegistryRevision(revision=1, adapter="cocotb", parser="results-xml",
                                  created_by=ACTOR, created_at=NOW),
        health=HealthRecord.unknown(PROVIDER_ID, 1, now=NOW),
    )


def service(
    *, store: FakeProviderStore | None = None,
    endpoints: EndpointApproval | None | object = _UNSET,
    entry: RegistryCandidate | None | object = _UNSET,
    adapter: StubAdapter | None = None,
    local_probe: Callable[[str], ProbeFindings] | None = None,
    dispatcher: Callable[[Callable[[], None]], None] | None = None,
) -> EdaProviderService:
    resolved = approval() if endpoints is _UNSET else endpoints
    registry_entry = candidate() if entry is _UNSET else entry
    return EdaProviderService(
        store or FakeProviderStore(),  # type: ignore[arg-type]
        protocols=FakeProtocols(resolved),  # type: ignore[arg-type]
        registry=FakeRegistry(registry_entry),  # type: ignore[arg-type]
        adapters=(lambda record: adapter) if adapter is not None else (lambda record: None),
        local_probe=local_probe,
        dispatcher=dispatcher,
    )


def registered(
    svc: EdaProviderService, *, vendor: str = "vcs", **spec_over: object,
) -> ProviderVersionRecord:
    record, created = svc.register(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        spec=make_spec(vendor, **spec_over), actor=ACTOR, now=NOW,
    )
    assert created is True
    return record


def start_test(
    svc: EdaProviderService, version_id: str, *, now: datetime = NOW
) -> ProviderProbeRecord:
    """发起探测并按轮询的方式读回：内联派发下这就是终态。"""

    submitted = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=version_id, actor=ACTOR, now=now,
    )
    return svc.get_probe(scope=SCOPE, probe_id=submitted.probe_id, now=now)


# ------------------------------------------------------------- 登记不等于能用


def test_registration_writes_no_capabilities() -> None:
    svc = service()

    record = registered(svc)

    assert record.status is ProviderStatus.PENDING
    assert record.granted_stages == ()
    assert record.granted_tools == ()
    assert record.source_probe_id is None
    assert record.capability_digest is None
    assert record.spec.checksum == make_spec().checksum


def test_registration_requires_live_endpoint_approval() -> None:
    svc = service(endpoints=approval(state=EndpointState.REVOKED))

    with pytest.raises(ConflictError, match="未生效"):
        registered(svc)
    assert svc._store.versions == {}  # type: ignore[union-attr]


def test_registration_requires_approved_endpoint_in_scope() -> None:
    svc = service(endpoints=None)

    with pytest.raises(InvalidRequestError, match="未在本作用域"):
        registered(svc)


def test_registration_rejects_non_canonical_endpoint() -> None:
    """差一个默认端口都不行：同端点不能存出两个身份。"""

    with pytest.raises(ValueError, match="逐字"):
        make_spec(endpoint="https://eda.example.com/bridge")


def test_registration_rejects_endpoint_not_matching_approval() -> None:
    svc = service()

    with pytest.raises(InvalidRequestError, match="逐字"):
        svc.register(
            scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
            spec=make_spec(endpoint="https://eda.example.com:443/other"),
            actor=ACTOR, now=NOW,
        )


def test_registration_requires_enabled_registry_entry() -> None:
    svc = service(entry=candidate(status=EntryStatus.DISABLED))

    with pytest.raises(ConflictError, match="停用"):
        registered(svc)


def test_registration_rejects_non_tool_entry() -> None:
    svc = service(entry=candidate(kind=EntryKind.PROTOCOL_GATEWAY))

    with pytest.raises(InvalidRequestError, match="tool"):
        registered(svc)


def test_registration_rejects_transport_protocol_mismatch() -> None:
    svc = service(entry=candidate(transport=Transport.HTTP))

    with pytest.raises(InvalidRequestError, match="传输方式"):
        registered(svc)


def test_missing_registry_entry_blocks_before_write() -> None:
    svc = service(entry=None)

    with pytest.raises(ConflictError, match="注册条目"):
        registered(svc)
    assert svc._store.versions == {}  # type: ignore[union-attr]


def test_re_register_same_config_is_idempotent() -> None:
    svc = service()
    first = registered(svc)

    again, created = svc.register(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        spec=make_spec(), actor=ACTOR, now=NOW + timedelta(minutes=1),
    )

    assert created is False
    assert again.provider_version_id == first.provider_version_id


# ------------------------------------------------------------------- 探测


def _ok_adapter(value: ProbeFindings | None = None) -> StubAdapter:
    return StubAdapter(DiscoverResult(status=AdapterStatus.OK, findings=value or findings()))


def test_probe_persists_discovery_from_bridge() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)

    submitted = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )
    # 202 语义：提交时只有 running，结论靠后续轮询拿。
    assert submitted.state is ProbeState.RUNNING

    probe = svc.get_probe(scope=SCOPE, probe_id=submitted.probe_id, now=NOW)

    assert probe.state is ProbeState.PASSED
    stored = store.get_probe(scope=SCOPE, probe_id=probe.probe_id)
    assert stored is not None and stored.findings is not None
    assert stored.findings.transport == "http"
    assert stored.findings.ran_simulation is False
    assert [item.name for item in stored.findings.tools] == ["vcs"]


def test_bridge_probe_is_attributed_to_the_bridge_not_the_host() -> None:
    """结论来源要如实：有桥时绝不能顺手拿宿主检查结果顶替 discovery。"""

    seen: list[str] = []

    def probe_local(vendor: str) -> ProbeFindings:
        seen.append(vendor)
        return findings(transport="local")

    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter(), local_probe=probe_local,
                  dispatcher=lambda task: None)
    record = registered(svc)
    probe_id = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    ).probe_id

    outcome = svc.run_connection_test(scope=SCOPE, probe_id=probe_id, now=NOW)

    assert outcome.source == SOURCE_BRIDGE
    assert seen == []
    assert outcome.probe.state is ProbeState.PASSED


def test_probe_deferred_until_dispatcher_runs() -> None:
    """API 要能立刻返回 202：running 行先落库，真实网络在派发后才发生。"""

    queued: list[Callable[[], None]] = []
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter(), dispatcher=queued.append)
    record = registered(svc)

    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )
    adapter = svc._adapters(record)  # type: ignore[union-attr]

    assert probe.state is ProbeState.RUNNING
    assert queued and adapter is not None and adapter.contexts == []  # type: ignore[union-attr]

    queued[0]()

    assert store.get_probe(scope=SCOPE, probe_id=probe.probe_id).state is ProbeState.PASSED  # type: ignore[union-attr]


def test_probe_makes_no_request_when_approval_lapsed() -> None:
    """审批到期后一次都不发：探测结论是 denied，而不是"连上了但没工具"。"""

    store = FakeProviderStore()
    stub = _ok_adapter()
    svc = service(store=store,
                  endpoints=approval(expires=NOW + timedelta(hours=1)), adapter=stub,
                  dispatcher=lambda task: None)
    record = registered(svc)
    probe_id = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    ).probe_id

    outcome = svc.run_connection_test(
        scope=SCOPE, probe_id=probe_id, now=NOW + timedelta(hours=2)
    )

    assert outcome.source == SOURCE_REFUSED
    assert stub.contexts == []
    assert outcome.probe.findings is not None
    assert outcome.probe.findings.failure is ProbeFailure.DENIED
    assert outcome.probe.findings.tools == ()
    assert outcome.probe.state is ProbeState.FAILED


def test_probe_falls_back_to_local_commercial_check_without_bridge() -> None:
    """没有桥就只做宿主检查：结果是 NOT_INSTALLED，且明确标注来源是 local。"""

    local = findings(
        reachable=False, protocol_ok=False, auth_ok=False,
        license=LicenseState.NOT_REPORTED, observed_vendor=None, protocol_version=None,
        tools=(), failure=ProbeFailure.NOT_INSTALLED, detail="VCS 可执行文件不在 PATH 上",
        transport="local",
    )
    seen: list[str] = []

    def probe_local(vendor: str) -> ProbeFindings:
        seen.append(vendor)
        return local

    store = FakeProviderStore()
    svc = service(store=store, local_probe=probe_local, dispatcher=lambda task: None)
    record = registered(svc)
    probe_id = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    ).probe_id

    outcome = svc.run_connection_test(scope=SCOPE, probe_id=probe_id, now=NOW)

    assert seen == ["vcs"]
    assert outcome.source == SOURCE_LOCAL
    assert outcome.probe.findings is not None
    assert outcome.probe.findings.failure is ProbeFailure.NOT_INSTALLED
    assert outcome.probe.findings.grants_capabilities is False


def test_unknown_vendor_without_bridge_is_unsupported_not_assumed() -> None:
    store = FakeProviderStore()
    svc = service(store=store, dispatcher=lambda task: None)  # 默认 adapters 工厂返回 None
    record = registered(svc, vendor="arbitrary")
    probe_id = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    ).probe_id

    outcome = svc.run_connection_test(scope=SCOPE, probe_id=probe_id, now=NOW)

    assert outcome.source == SOURCE_LOCAL
    assert outcome.probe.findings.failure is ProbeFailure.UNSUPPORTED  # type: ignore[union-attr]
    assert "未配置外部 EDA 桥" in outcome.probe.findings.detail  # type: ignore[union-attr]


def test_probe_replay_does_not_reprobe() -> None:
    stub = _ok_adapter()
    svc = service(adapter=stub)
    record = registered(svc)
    probe_id = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    ).probe_id

    again = svc.run_connection_test(scope=SCOPE, probe_id=probe_id, now=NOW)

    assert again.source == SOURCE_REPLAY
    assert len(stub.contexts) == 1


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (TimeoutError("read timeout"), ProbeFailure.TIMEOUT),
        (ConnectionError("connection refused"), ProbeFailure.UNREACHABLE),
        (EndpointDeniedError("目标被出站策略拒绝"), ProbeFailure.DENIED),
        (ToolNotInstalledError("verilator 未安装"), ProbeFailure.NOT_INSTALLED),
        (UnsupportedToolError("没有该协议适配器"), ProbeFailure.UNSUPPORTED),
        (RuntimeError("桥返回了无法归类的内容"), ProbeFailure.UNCERTAIN),
    ],
)
def test_probe_exception_is_classified_and_persisted(
    exc: BaseException, expected: ProbeFailure
) -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=StubAdapter(raises=exc))
    record = registered(svc)

    probe = start_test(svc, record.provider_version_id)

    assert probe.state is ProbeState.FAILED
    assert probe.findings is not None
    assert probe.findings.failure is expected
    assert probe.findings.tools == ()


def test_probe_background_crash_is_salvaged_as_uncertain() -> None:
    """存储本身报错时也不许把 running 留成永远的进行中。"""

    class Boom(FakeProviderStore):
        def require_version(self, **kwargs: object):
            if self.probes:
                raise RuntimeError("数据库连接中断")
            return super().require_version(**kwargs)  # type: ignore[arg-type]

    store = Boom()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)

    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )

    assert store.probes[probe.probe_id].state is ProbeState.FAILED
    assert store.probes[probe.probe_id].findings is not None
    assert store.probes[probe.probe_id].findings.failure is ProbeFailure.UNCERTAIN


def test_stale_running_probe_is_reaped_on_read() -> None:
    store = FakeProviderStore()
    svc = service(store=store, dispatcher=lambda task: None)
    record = registered(svc)
    probe_id = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    ).probe_id

    read = svc.get_probe(scope=SCOPE, probe_id=probe_id,
                         now=NOW + timedelta(seconds=PROBE_DEADLINE_S + 1))

    assert store.reap_calls == 1
    assert read.state is ProbeState.FAILED
    assert read.findings is not None and read.findings.failure is ProbeFailure.LOST


def test_probe_requires_known_version() -> None:
    svc = service()

    with pytest.raises(ResourceNotFoundError):
        svc.start_connection_test(
            scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
            provider_version_id="pv-missing", actor=ACTOR, now=NOW,
        )


def test_probe_rejects_other_providers_version_as_404() -> None:
    svc = service()
    record = registered(svc)

    with pytest.raises(ResourceNotFoundError):
        svc.start_connection_test(
            scope=SCOPE, tenant_id="other", provider_id="eda-other",
            provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
        )


@pytest.mark.parametrize("status", [ProviderStatus.DISABLED, ProviderStatus.ARCHIVED])
def test_probe_refuses_retired_versions(status: ProviderStatus) -> None:
    store = FakeProviderStore()
    svc = service(store=store)
    record = registered(svc)
    store.versions[record.provider_version_id] = replace(record, status=status)

    with pytest.raises(ConflictError, match="不再探测"):
        svc.start_connection_test(
            scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
            provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
        )


# ------------------------------------------------------------------- 批准


def test_approve_grants_only_discovered_and_approved_tools() -> None:
    store = FakeProviderStore()
    value = findings(tools=(tool("vcs"), tool("elsewhere", adapter="vendor", parser="native")))
    svc = service(store=store, adapter=StubAdapter(DiscoverResult(
        status=AdapterStatus.OK, findings=value)))
    record = registered(svc)
    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )

    approved = svc.approve(
        scope=SCOPE, provider_version_id=record.provider_version_id,
        probe_id=probe.probe_id, actor="user:bob", now=NOW,
    )

    assert approved.status is ProviderStatus.ACTIVE
    assert [item.name for item in approved.granted_tools] == ["vcs"]
    assert approved.granted_stages == (StageKind.SIMULATION,)
    assert approved.source_probe_id == probe.probe_id
    assert approved.capability_digest == value.capability_digest()
    assert approved.approved_adapters() == (("cocotb", "results-xml"),)
    assert approved.unified_stages == ("simulation",)
    assert record.unified_stages == ()
    assert replace(approved, capabilities={**approved.capabilities, "source_probe_id": None}).unified_stages == ()
    assert approved.digest == approved.checksum


def test_approve_is_idempotent_for_same_probe() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)
    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )
    svc.approve(scope=SCOPE, provider_version_id=record.provider_version_id,
                probe_id=probe.probe_id, actor="user:bob", now=NOW)

    again = svc.approve(
        scope=SCOPE, provider_version_id=record.provider_version_id,
        probe_id=probe.probe_id, actor="user:bob", now=NOW + timedelta(minutes=1),
    )

    assert again.status is ProviderStatus.ACTIVE
    assert len(store.status_calls) == 1


def test_approve_rejects_replay_transport() -> None:
    """scripted 是测试回放，不是现场：它能存结论，但不能被批准成能力。"""

    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter(findings(transport="scripted")))
    record = registered(svc)
    probe = start_test(svc, record.provider_version_id)

    assert probe.state is ProbeState.PASSED
    with pytest.raises(ConflictError, match="非现场通道"):
        svc.approve(scope=SCOPE, provider_version_id=record.provider_version_id,
                    probe_id=probe.probe_id, actor="user:bob", now=NOW)


def test_approve_rejects_probe_that_found_nothing() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=StubAdapter(DiscoverResult(
        status=AdapterStatus.NOT_INSTALLED,
        findings=findings(reachable=False, protocol_ok=False, auth_ok=False,
                          license=LicenseState.NOT_REPORTED, observed_vendor=None, tools=(),
                          failure=ProbeFailure.NOT_INSTALLED),
    )))
    record = registered(svc)
    probe = start_test(svc, record.provider_version_id)

    with pytest.raises(ConflictError, match="四层全通"):
        svc.approve(scope=SCOPE, provider_version_id=record.provider_version_id,
                    probe_id=probe.probe_id, actor="user:bob", now=NOW)


def test_approve_rejects_running_probe() -> None:
    store = FakeProviderStore()
    svc = service(store=store, dispatcher=lambda task: None)
    record = registered(svc)
    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )

    with pytest.raises(ConflictError, match="尚未终结"):
        svc.approve(scope=SCOPE, provider_version_id=record.provider_version_id,
                    probe_id=probe.probe_id, actor="user:bob", now=NOW)


def test_approve_rejects_probe_from_another_version() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    mine = registered(svc)
    other = replace(mine, provider_version_id="pv-other")
    store.versions["pv-other"] = other
    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=mine.provider_version_id, actor=ACTOR, now=NOW,
    )

    with pytest.raises(ResourceNotFoundError):
        svc.approve(scope=SCOPE, provider_version_id="pv-other",
                    probe_id=probe.probe_id, actor="user:bob", now=NOW)


def test_approve_rejects_tampered_probe_body() -> None:
    """探测行内容被换掉而 checksum 不变 → 拒绝批准（能力必须有可核对的来源）。"""

    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)
    probe = start_test(svc, record.provider_version_id)
    stored = store.probes[probe.probe_id]
    store.probes[probe.probe_id] = replace(stored, findings=findings(tools=(tool("xrun"),)))

    with pytest.raises(ArtifactIntegrityError, match="落库摘要"):
        svc.approve(scope=SCOPE, provider_version_id=record.provider_version_id,
                    probe_id=probe.probe_id, actor="user:bob", now=NOW)


def test_approve_rejects_mismatched_capability_digest() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)
    probe = start_test(svc, record.provider_version_id)
    stored = store.probes[probe.probe_id]
    store.probes[probe.probe_id] = replace(stored, capability_digest="sha256:" + "0" * 64)

    with pytest.raises(ArtifactIntegrityError, match="能力摘要"):
        svc.approve(scope=SCOPE, provider_version_id=record.provider_version_id,
                    probe_id=probe.probe_id, actor="user:bob", now=NOW)


def test_approve_requires_endpoint_still_active() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)
    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )
    svc._protocols.value = approval(state=EndpointState.REVOKED)  # type: ignore[attr-defined]

    with pytest.raises(ConflictError, match="未生效"):
        svc.approve(scope=SCOPE, provider_version_id=record.provider_version_id,
                    probe_id=probe.probe_id, actor="user:bob", now=NOW)


def test_approve_refuses_archived_version() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)
    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )
    store.versions[record.provider_version_id] = replace(record, status=ProviderStatus.ARCHIVED)

    with pytest.raises(ConflictError, match="已归档"):
        svc.approve(scope=SCOPE, provider_version_id=record.provider_version_id,
                    probe_id=probe.probe_id, actor="user:bob", now=NOW)


# --------------------------------------------------------------- 启停与绑定


def test_transition_never_grants_active() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)

    with pytest.raises(InvalidRequestError, match="只能由批准"):
        svc.transition(scope=SCOPE, provider_version_id=record.provider_version_id,
                       status=ProviderStatus.ACTIVE, actor=ACTOR, now=NOW)
    assert store.status_calls == []


def test_transition_matrix() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)
    vid = record.provider_version_id

    blocked = svc.transition(scope=SCOPE, provider_version_id=vid,
                             status=ProviderStatus.BLOCKED, actor=ACTOR, now=NOW)
    assert blocked.status is ProviderStatus.BLOCKED

    with pytest.raises(ConflictError, match="不允许"):
        svc.transition(scope=SCOPE, provider_version_id=vid,
                       status=ProviderStatus.PENDING, actor=ACTOR, now=NOW)

    disabled = svc.transition(scope=SCOPE, provider_version_id=vid,
                              status=ProviderStatus.DISABLED, actor=ACTOR, now=NOW)
    archived = svc.transition(scope=SCOPE, provider_version_id=vid,
                              status=ProviderStatus.ARCHIVED, actor=ACTOR, now=NOW)
    assert disabled.status is ProviderStatus.DISABLED
    assert archived.status is ProviderStatus.ARCHIVED

    with pytest.raises(ConflictError, match="不允许"):
        svc.transition(scope=SCOPE, provider_version_id=vid,
                       status=ProviderStatus.DISABLED, actor=ACTOR, now=NOW)


def test_recovery_after_block_needs_a_new_probe_and_approval() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)
    vid = record.provider_version_id
    first = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=vid, actor=ACTOR, now=NOW,
    )
    svc.approve(scope=SCOPE, provider_version_id=vid, probe_id=first.probe_id,
                actor="user:bob", now=NOW)

    blocked = svc.transition(scope=SCOPE, provider_version_id=vid,
                             status=ProviderStatus.BLOCKED, actor=ACTOR, now=NOW)
    second = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=vid, actor=ACTOR, now=NOW + timedelta(minutes=5),
    )
    revived = svc.approve(scope=SCOPE, provider_version_id=vid, probe_id=second.probe_id,
                          actor="user:bob", now=NOW + timedelta(minutes=6))

    assert blocked.status is ProviderStatus.BLOCKED
    assert revived.status is ProviderStatus.ACTIVE
    assert revived.source_probe_id == second.probe_id


def test_require_bindable_checks_every_layer() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter(),
                  endpoints=approval(expires=NOW + timedelta(hours=1)))
    record = registered(svc)
    vid = record.provider_version_id

    with pytest.raises(ConflictError, match="未处于可用状态"):
        svc.require_bindable(scope=SCOPE, provider_version_id=vid,
                             stage=StageKind.SIMULATION, now=NOW)

    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=vid, actor=ACTOR, now=NOW,
    )
    svc.approve(scope=SCOPE, provider_version_id=vid, probe_id=probe.probe_id,
                actor="user:bob", now=NOW)

    assert svc.require_bindable(scope=SCOPE, provider_version_id=vid,
                                stage=StageKind.SIMULATION, now=NOW).status is ProviderStatus.ACTIVE
    with pytest.raises(ConflictError, match="未批准该阶段"):
        svc.require_bindable(scope=SCOPE, provider_version_id=vid,
                             stage=StageKind.FORMAL, now=NOW)
    with pytest.raises(ConflictError, match="未生效"):
        svc.require_bindable(scope=SCOPE, provider_version_id=vid, stage=StageKind.SIMULATION,
                             now=NOW + timedelta(days=1))


# ------------------------------------------------------------- API 投影


def test_execution_context_resolves_project_provider_from_workspace_run() -> None:
    class RecordingStore(FakeProviderStore):
        def __init__(self) -> None:
            super().__init__()
            self.lookup_scopes: list[ResourceScope] = []

        def require_version(self, *, scope: ResourceScope, provider_version_id: str):
            self.lookup_scopes.append(scope)
            return super().require_version(scope=scope, provider_version_id=provider_version_id)

    store = RecordingStore()
    svc = service(store=store, adapter=_ok_adapter())
    project_scope = ResourceScope.project_scope(TENANT, "cpu-project")
    workspace_scope = ResourceScope.workspace_scope(TENANT, "cpu-project", "dev", ACTOR)
    record, created = svc.register(
        scope=project_scope, tenant_id=TENANT, provider_id=PROVIDER_ID,
        spec=make_spec(), actor=ACTOR, now=NOW,
    )
    assert created is True
    probe = svc.start_connection_test(
        scope=project_scope, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )
    settled = svc.get_probe(scope=project_scope, probe_id=probe.probe_id, now=NOW)
    svc.approve(
        scope=project_scope, provider_version_id=record.provider_version_id,
        probe_id=settled.probe_id, actor="user:bob", now=NOW,
    )

    version, context, _adapter = svc.execution_context(
        scope=workspace_scope, provider_version_id=record.provider_version_id,
        stage=StageKind.SIMULATION, now=NOW,
    )

    assert version.provider_version_id == record.provider_version_id
    assert context.provider_version_id == record.provider_version_id
    assert store.lookup_scopes[-1] == project_scope


def test_describe_exposes_four_independent_facts() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)
    vid = record.provider_version_id

    pending = svc.describe(scope=SCOPE, provider_version_id=vid)
    assert pending["facts"] == {"registered": True, "probe_passed": False,
                               "license_available": False, "simulation_passed": False}
    assert pending["connection"] is None

    probe = svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=vid, actor=ACTOR, now=NOW,
    )
    svc.approve(scope=SCOPE, provider_version_id=vid, probe_id=probe.probe_id,
                actor="user:bob", now=NOW)

    view = svc.describe(scope=SCOPE, provider_version_id=vid)

    assert view["status"] == "active"
    assert view["facts"]["probe_passed"] is True
    assert view["facts"]["license_available"] is True
    # 红线 1/9：探测通过 + 能力批准，也永远不等于仿真 PASS。
    assert view["facts"]["simulation_passed"] is False
    assert view["tools"][0]["parser"] == "results-xml"


def test_describe_probe_view_has_no_simulation_field_leak() -> None:
    store = FakeProviderStore()
    svc = service(store=store, adapter=_ok_adapter())
    record = registered(svc)
    svc.start_connection_test(
        scope=SCOPE, tenant_id=TENANT, provider_id=PROVIDER_ID,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=NOW,
    )

    view = svc.describe(scope=SCOPE, provider_version_id=record.provider_version_id)

    assert view["connection"]["findings"]["ran_simulation"] is False


# ------------------------------------------------------------- 装配根默认值


def test_bridge_factory_requires_configuration_and_matching_endpoint() -> None:
    record = replace(registered(service()), spec=make_spec())

    assert bridge_adapter_factory(record, env={}) is None
    wrong = bridge_adapter_factory(record, env={
        "CDA_MCP_ENDPOINT_ID": "other-eda", "CDA_MCP_ENDPOINT_URI": URI,
    })
    assert wrong is None


def test_bridge_factory_builds_mcp_adapter_from_env() -> None:
    record = registered(service())

    adapter = bridge_adapter_factory(record, env={
        "CDA_MCP_ENDPOINT_ID": ENDPOINT_ID, "CDA_MCP_ENDPOINT_URI": URI,
        "CDA_MCP_ALLOWED_HOSTS": "eda.example.com", "CDA_MCP_SECRET_REF": "eda-bridge",
    })

    assert adapter is not None
    assert adapter.transport_label == "mcp"


@pytest.mark.parametrize("vendor", ["vcs", "xcelium", "questa", "arbitrary"])
@pytest.mark.parametrize("protocol", ["http", "mcp"])
def test_database_approval_builds_adapter_without_deployment_endpoint(vendor, protocol) -> None:
    from app.tools.eda.commercial import COMMERCIAL_ADAPTERS
    from app.tools.eda.remote_adapter import McpBridgeAdapter

    record = replace(registered(service()), spec=make_spec(vendor, protocol=protocol))
    approved = approval().model_copy(update={"protocol": ProtocolKind(protocol)})
    adapter = bridge_adapter_factory(record, approval=approved, env={})
    assert type(adapter) is COMMERCIAL_ADAPTERS.get(vendor, McpBridgeAdapter)
    assert adapter.transport_label == protocol


@pytest.mark.parametrize("change", [
    {"endpoint_id": "other-eda"},
    {"state": EndpointState.REVOKED},
    {"expires_at": datetime(2000, 1, 1, tzinfo=UTC)},
    {"protocol": ProtocolKind.HTTP},
    {"scope": ResourceScope.tenant_scope("other")},
    {"target": EndpointTarget(scheme="https", host="other.example.com", path="/bridge")},
])
def test_database_bridge_rejects_mismatched_or_expired_approval(change) -> None:
    record = registered(service())
    with pytest.raises(EndpointDeniedError):
        bridge_adapter_factory(record, approval=approval().model_copy(update=change), env={})


def test_deployment_bridge_does_not_mix_a_different_uri() -> None:
    record = registered(service())
    assert bridge_adapter_factory(record, env={
        "CDA_MCP_ENDPOINT_ID": ENDPOINT_ID,
        "CDA_MCP_ENDPOINT_URI": "https://different.example.com:443/bridge",
    }) is None


def test_database_bridge_enforces_outbound_network_policy() -> None:
    target = EndpointTarget(scheme="https", host="169.254.169.254", path="/bridge")
    record = replace(registered(service()), spec=make_spec(endpoint=target.uri))
    with pytest.raises(EndpointDeniedError):
        bridge_adapter_factory(record, approval=approval().model_copy(update={"target": target}), env={})


def test_default_service_probes_database_http_endpoint_without_environment() -> None:
    """真实本地 HTTP 合同测试；桥夹具没有 EDA 工具，不构成商业仿真验收。"""
    import json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    received: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            received.append(self.headers.get("x-cda-operation", ""))
            body = json.dumps({
                "reachable": True, "protocol_ok": True, "auth_ok": True,
                "vendor": "vcs", "tools": [], "license": "not_reported",
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return None  # 测试服务不记录 HTTP 请求正文或凭据。

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        target = EndpointTarget(scheme="http", host="127.0.0.1", port=server.server_port, path="/bridge")
        approved = approval().model_copy(update={
            "target": target, "protocol": ProtocolKind.HTTP,
            "allow_private": True, "allow_plain_http": True,
            "private_reason": "unit test loopback HTTP server for bridge contract",
        })
        store = FakeProviderStore()
        svc = EdaProviderService(
            store, protocols=FakeProtocols(approved),
            registry=FakeRegistry(candidate(transport=Transport.HTTP)), env={},
        )
        record = registered(svc, protocol="http", endpoint=target.uri, secret_ref=None)
        probe = start_test(svc, record.provider_version_id)
        assert received == ["discover"]
        assert probe.state is ProbeState.FAILED
        assert probe.findings.transport == "http"
        assert probe.findings.ran_simulation is False
        assert not probe.findings.grants_capabilities
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_unexpected_probe_error_does_not_leak_raw_credentials(caplog) -> None:
    credential = "unlabelled-private-material"
    svc = service(adapter=StubAdapter(raises=RuntimeError(credential)))
    record = registered(svc)
    probe = start_test(svc, record.provider_version_id)
    assert credential not in caplog.text
    assert credential not in probe.findings.detail
    assert "RuntimeError" in probe.findings.detail


def test_bridge_factory_refuses_non_mcp_protocol() -> None:
    spec = make_spec(protocol="rpc", endpoint="https://eda.example.com:443/bridge")
    record = replace(registered(service()), spec=spec)

    assert bridge_adapter_factory(record, env={
        "CDA_MCP_ENDPOINT_ID": ENDPOINT_ID, "CDA_MCP_ENDPOINT_URI": URI,
    }) is None
