"""unified_16b 在真实 MySQL 上的存储契约：EDA provider 生命周期 → 绑定 → 执行/回执/租约。

单元层（``tests/unit/test_provider_service.py``、``test_execution_service.py``）用假
存储盯「服务不该越过什么」；这一层盯「越过以后数据库里究竟留下了什么」：

* ``UNIQUE(attempt_id)`` 是「一次 attempt 只有一个远程作业」的最后防线——并发重放
  只能读回同一行，插不出第二个作业；
* 回执 ``UNIQUE(execution_id, seq)`` 配 ``SELECT ... FOR UPDATE``：两个 Worker 同时
  追加时要么拿到不同序号、要么撞冲突，绝不出现重号或丢行；
* 租约接管把执行行的 fence 加一，旧持有者随后的 ``advance`` / ``heartbeat`` 全部撞墙；
* provider 探测一旦终态就不可回写，``ACTIVE`` 只能由**通过的现场探测**设置；
* 本地容器回执在存储层就被拒绝——它的身份属于容器台账，不是远程执行表；
* 已落库正文被旁路改写后，读回必须报完整性事故，而不是安静地返回假结论。

这里不连任何真实 EDA 网络：适配器是脚本化的假件，但 SQL 全部跑在一次性 scratch
库上，断言的取值来自 ``SELECT`` 的真实结果。
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.protocols.models import (
    EndpointApproval,
    EndpointState,
    EndpointTarget,
    ProtocolKind,
)
from app.protocols.store import ProtocolStore
from app.registry.models import (
    Ecosystem,
    EntryKind,
    EntryStatus,
    RegistryEntry,
    RegistryRevision,
    SourceKind,
    Transport,
)
from app.registry.store import RegistryStore
from app.security.scope import ResourceScope
from app.tools.eda.remote_adapter import (
    AdapterStatus,
    DiscoverResult,
    ProviderContext,
)
from app.verification.execution_models import (
    TRANSPORT_LOCAL,
    TRANSPORT_REMOTE,
    ExecutionLease,
    ExecutionReceiptRow,
    ExecutionState,
    LeaseState,
    LocalContainerReceipt,
    ReceiptTool,
    RemoteExecutionRecord,
    RemoteProviderReceipt,
    SubmitIdentity,
    digest_idempotency_key,
)
from app.verification.execution_store import RemoteExecutionStore
from app.verification.provider_models import (
    DiscoveredTool,
    LicenseState,
    ProbeFindings,
    ProbeState,
    ProviderStatus,
    RemoteProviderSpec,
    probe_running_placeholder,
)
from app.verification.provider_service import EdaProviderService
from app.verification.provider_store import EdaProviderStore
from app.workflow.unified.models import StageKind
from tests.integration.test_verification_tasks_mysql import Fixture
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_mysql

pytestmark = pytest.mark.storage_docker

ACTOR = "user:it-edx"
#: 与被测作用域对齐；tenant id 受 SCOPE_ID_PATTERN 上限 24 约束。
TENANT_PREFIX = "it-edx-"
ENDPOINT_ID = "acme-eda"
PROVIDER_ID = "eda-acme"
URI = "https://eda.example.com:443/bridge"
SECRET_REF = "eda-bridge"
STAGE = StageKind.SIMULATION
JOB = "job-9"
REPORT = "results.xml"


def _now() -> datetime:
    return datetime.now(UTC)


def _tenant() -> str:
    return TENANT_PREFIX + uuid4().hex[:10]


def _digest(seed: str) -> str:
    return text_bundle_digest({"seed": seed})


@pytest.fixture(scope="module")
def unified_mysql(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    """一条库跑完整组用例：容器起停比用例本身贵得多，行由各用例自行清理。"""

    root = tmp_path_factory.mktemp("eda-executions")
    with isolated_unified_mysql(root, unified=True, ready_ledger=True) as opened:
        yield opened


# ------------------------------------------------------------------ 治理前置


def endpoint(tenant: str, *, scope: ResourceScope | None = None,
             state: EndpointState = EndpointState.APPROVED,
             expires: datetime | None = None) -> EndpointApproval:
    """端点批准记录；``scope`` 不给就落在租户级（端点主键含 scope_key，可重用 id）。"""

    moment = _now()
    return EndpointApproval(
        endpoint_id=ENDPOINT_ID, protocol=ProtocolKind.MCP,
        scope=scope or ResourceScope.tenant_scope(tenant),
        target=EndpointTarget(scheme="https", host="eda.example.com", port=443, path="/bridge"),
        state=state, requested_by=ACTOR, approved_by="user:boss", approved_at=moment,
        expires_at=expires, note="集成测试端点", created_at=moment, updated_at=moment,
    )


def spec(vendor: str = "vcs", **overrides: object) -> RemoteProviderSpec:
    base: dict[str, object] = {
        "vendor": vendor, "protocol": "mcp", "adapter_version": "bridge-1",
        "endpoint_id": ENDPOINT_ID, "endpoint": URI, "secret_ref": SECRET_REF,
    }
    base.update(overrides)
    return RemoteProviderSpec.model_validate(base)


def discovered(name: str = "vcs", *, adapter: str = "cocotb", parser: str = "results-xml",
               stages: tuple[str, ...] = ("simulation",)) -> DiscoveredTool:
    return DiscoveredTool(
        name=name, version="U-2023.03", adapter=adapter, parser=parser, stages=stages,
        native_report=REPORT, license_state=LicenseState.AVAILABLE,
    )


def findings(*, transport: str = "http", tools: tuple[DiscoveredTool, ...] | None = None,
             **overrides: object) -> ProbeFindings:
    payload: dict[str, object] = {
        "reachable": True, "protocol_ok": True, "auth_ok": True,
        "license": LicenseState.AVAILABLE, "observed_vendor": "vcs",
        "protocol_version": "1", "tools": list(tools) if tools is not None else [discovered()],
        "detail": "discovery 完成", "transport": transport,
    }
    payload.update(overrides)
    return ProbeFindings.model_validate(payload)


class ScriptedBridge:
    """只回答 ``discover``：探测结论由脚本给定，网络一概不碰。"""

    def __init__(self, value: ProbeFindings | None = None, *, error: Exception | None = None) -> None:
        self.value = value if value is not None else findings()
        self.error = error
        self.calls = 0

    def discover(self, ctx: ProviderContext) -> DiscoverResult:
        del ctx
        self.calls += 1
        if self.error is not None:
            raise self.error
        return DiscoverResult(status=AdapterStatus.OK, findings=self.value, detail="ok")


def harness(
    opened: UnifiedMySQLFixture, tenant: str, *, scope: ResourceScope | None = None,
    provider_id: str = PROVIDER_ID, bridge: ScriptedBridge | None = None,
    register_entry: bool = True,
) -> tuple[EdaProviderService, EdaProviderStore, ResourceScope, ScriptedBridge]:
    """把 provider 服务接到真实 MySQL 上，并把端点/注册条目这些前置治理事实铺好。

    端点主键含 ``scope_key``、注册条目主键是 ``(tenant_id, entry_id)``；同一个
    租户里反复搭台（先 ``harness`` 再 ``approved_provider``）必须幂等，否则第二轮
    直接撞``endpoint 已登记``。而同一租户开多个隔离作用域时又要换
    ``provider_id``，否则注册条目撞主键。
    """

    scope = scope or ResourceScope.tenant_scope(tenant)
    protocols = ProtocolStore(opened.database)
    registry = RegistryStore(opened.database)
    store = EdaProviderStore(opened.database)
    adapter = bridge if bridge is not None else ScriptedBridge()
    if protocols.get_endpoint(scope=scope, endpoint_id=ENDPOINT_ID) is None:
        protocols.create_endpoint(endpoint(tenant, scope=scope))
    if register_entry and registry.get(tenant=tenant, entry_id=provider_id) is None:
        registry.create(
            entry=RegistryEntry(
                entry_id=provider_id, kind=EntryKind.TOOL, source_kind=SourceKind.COMMERCIAL,
                ecosystem=Ecosystem.GENERIC, transport=Transport.MCP, scope=scope,
                display_name="acme eda", status=EntryStatus.ENABLED,
            ),
            revision=RegistryRevision(revision=1, adapter="cocotb", parser="results-xml"),
        )
    service = EdaProviderService(
        store, protocols=protocols, registry=registry, adapters=lambda _record: adapter,
    )
    return service, store, scope, adapter


def approved_provider(
    opened: UnifiedMySQLFixture, tenant: str, **kwargs: object,
) -> tuple[EdaProviderService, EdaProviderStore, ResourceScope, str]:
    """走完 register → probe → approve，返回可直接绑定的 provider 版本。"""

    service, store, scope, _ = harness(opened, tenant, **kwargs)  # type: ignore[arg-type]
    provider_id = str(kwargs.get("provider_id") or PROVIDER_ID)
    record, created = service.register(
        scope=scope, tenant_id=tenant, provider_id=provider_id, spec=spec(),
        actor=ACTOR, now=_now(),
    )
    assert created is True
    probe = service.start_connection_test(
        scope=scope, tenant_id=tenant, provider_id=provider_id,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=_now(),
    )
    # 202 语义：派发时立刻返回的就是一条 running 行，结论得轮询再读。
    assert probe.state is ProbeState.RUNNING
    settled = service.run_connection_test(
        scope=scope, probe_id=probe.probe_id, now=_now(),
    )
    assert settled.probe.state is ProbeState.PASSED
    active = service.approve(
        scope=scope, provider_version_id=record.provider_version_id,
        probe_id=settled.probe.probe_id, actor="user:boss", now=_now(),
    )
    assert active.status is ProviderStatus.ACTIVE
    return service, store, scope, record.provider_version_id


def raw_version(store: EdaProviderStore, scope: ResourceScope, tenant: str,
                provider_id: str = PROVIDER_ID) -> Any:
    """只经过 store 的裸登记（跳过端点/注册条目复核），给存储层用例用。"""

    record, _ = store.register_version(
        scope=scope, tenant_id=tenant, provider_id=provider_id, spec=spec(),
        actor=ACTOR, now=_now(),
    )
    return record


# ------------------------------------------------------------------ provider 生命周期


def test_register_is_append_only_and_replays_identical_spec(unified_mysql: UnifiedMySQLFixture) -> None:
    """同样的配置重放不催生空版本；改一个字才追加 version 2。"""

    tenant = _tenant()
    service, store, scope, _ = harness(unified_mysql, tenant)
    first, created = service.register(
        scope=scope, tenant_id=tenant, provider_id="eda-acme", spec=spec(),
        actor=ACTOR, now=_now(),
    )
    again, replayed = service.register(
        scope=scope, tenant_id=tenant, provider_id="eda-acme", spec=spec(),
        actor=ACTOR, now=_now(),
    )
    assert created is True and replayed is False
    assert again.provider_version_id == first.provider_version_id
    # 登记只写配置：能力恒为空，状态必须是 pending，不许自带 ACTIVE。
    assert first.status is ProviderStatus.PENDING
    assert first.granted_stages == ()
    assert first.granted_tools == ()
    assert first.source_probe_id is None

    second, bumped = service.register(
        scope=scope, tenant_id=tenant, provider_id="eda-acme",
        spec=spec(notes="换一份备注就是新版本"), actor=ACTOR, now=_now(),
    )
    assert bumped is True
    assert (second.version, second.provider_version_id) != (first.version, first.provider_version_id)
    assert store.list_versions(scope=scope, tenant_id=tenant, provider_id="eda-acme")
    assert len(store.list_versions(scope=scope, tenant_id=tenant)) == 2

    with pytest.raises(ValidationError, match="未知 provider 品牌"):
        spec(vendor="not-a-vendor")


def test_provider_versions_do_not_leak_across_scopes(unified_mysql: UnifiedMySQLFixture) -> None:
    """另一个租户读不到、也批准不了别人的版本——scope_key 是硬边界。"""

    owner, outsider = _tenant(), _tenant()
    service, store, scope, _ = harness(unified_mysql, owner)
    record, _ = service.register(
        scope=scope, tenant_id=owner, provider_id="eda-acme", spec=spec(),
        actor=ACTOR, now=_now(),
    )
    foreign = ResourceScope.tenant_scope(outsider)
    assert store.find_version(scope=foreign, provider_version_id=record.provider_version_id) is None
    with pytest.raises(ResourceNotFoundError):
        store.require_version(scope=foreign, provider_version_id=record.provider_version_id)
    with pytest.raises(ResourceNotFoundError):
        service.approve(
            scope=foreign, provider_version_id=record.provider_version_id,
            probe_id=uuid4().hex, actor="user:boss", now=_now(),
        )
    assert store.list_versions(scope=foreign, tenant_id=outsider) == ()


def test_probe_terminal_state_cannot_be_rewritten(unified_mysql: UnifiedMySQLFixture) -> None:
    """探测一旦终结：同结论幂等回放，不同结论直接拒绝——否则批准依据可被事后替换。"""

    tenant = _tenant()
    service, store, scope, _ = harness(unified_mysql, tenant)
    record, _ = service.register(
        scope=scope, tenant_id=tenant, provider_id="eda-acme", spec=spec(),
        actor=ACTOR, now=_now(),
    )
    probe = store.start_probe(
        scope=scope, tenant_id=tenant, provider_id="eda-acme",
        provider_version_id=record.provider_version_id, actor=ACTOR, now=_now(),
    )
    assert probe.state is ProbeState.RUNNING
    assert probe.terminal is False
    # running 行只有占位正文：结论还没产生，findings 必须是空，不能读成“已探测不可达”。
    assert probe.findings is None
    assert probe.result_checksum == text_bundle_digest(probe_running_placeholder())

    won, changed = store.finish_probe(scope=scope, probe_id=probe.probe_id,
                                      findings=findings(), now=_now())
    assert changed is True and won.state is ProbeState.PASSED
    assert won.findings is not None and len(won.findings.tools) == 1

    replay, mutated = store.finish_probe(scope=scope, probe_id=probe.probe_id,
                                         findings=findings(), now=_now())
    assert mutated is False and replay.probe_id == won.probe_id

    with pytest.raises(ConflictError, match="终态"):
        store.finish_probe(scope=scope, probe_id=probe.probe_id,
                           findings=findings(tools=(discovered(name="other"),)), now=_now())
    # 拒绝之后库里那行仍然是原来的结论。
    assert store.get_probe(scope=scope, probe_id=probe.probe_id).result_checksum == won.result_checksum


def test_probe_requires_an_existing_version_and_writes_only_the_nine_columns(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    """探测必须挂在真实存在的版本上；``note_remote_job`` 只写一次、不改状态。"""

    tenant = _tenant()
    _, store, scope, _ = harness(unified_mysql, tenant)
    with pytest.raises(ResourceNotFoundError):
        store.start_probe(scope=scope, tenant_id=tenant, provider_id="eda-acme",
                          provider_version_id=uuid4().hex, actor=ACTOR, now=_now())

    service, _, _, provider_version_id = approved_provider(unified_mysql, tenant)
    probe = service.list_probes(scope=scope, provider_id="eda-acme",
                                provider_version_id=provider_version_id)[0]
    noted = store.note_remote_job(scope=scope, probe_id=probe.probe_id, remote_job_id=JOB)
    assert noted.remote_job_id == JOB and noted.state is ProbeState.PASSED
    with pytest.raises(ConflictError, match="已回写"):
        store.note_remote_job(scope=scope, probe_id=probe.probe_id, remote_job_id="job-other")
    with pytest.raises(InvalidRequestError):
        store.note_remote_job(scope=scope, probe_id=probe.probe_id, remote_job_id="")


def test_active_only_comes_from_a_grantable_passed_probe(unified_mysql: UnifiedMySQLFixture) -> None:
    """``ACTIVE`` 没有手工开关；回放通道的通过结论也不能当批准依据。"""

    tenant = _tenant()
    service, store, scope, _ = harness(unified_mysql, tenant)
    record, _ = service.register(
        scope=scope, tenant_id=tenant, provider_id="eda-acme", spec=spec(),
        actor=ACTOR, now=_now(),
    )
    with pytest.raises(InvalidRequestError, match="ACTIVE"):
        service.transition(scope=scope, provider_version_id=record.provider_version_id,
                           status=ProviderStatus.ACTIVE, actor=ACTOR, now=_now())

    # 探测还没终结：不许批准。
    pending = store.start_probe(
        scope=scope, tenant_id=tenant, provider_id="eda-acme",
        provider_version_id=record.provider_version_id, actor=ACTOR, now=_now(),
    )
    with pytest.raises(ConflictError, match="尚未终结"):
        service.approve(scope=scope, provider_version_id=record.provider_version_id,
                        probe_id=pending.probe_id, actor="user:boss", now=_now())

    # 结论来自回放通道：即使 passed 也不给批准。
    scripted = store.start_probe(
        scope=scope, tenant_id=tenant, provider_id="eda-acme",
        provider_version_id=record.provider_version_id, actor=ACTOR, now=_now(),
    )
    store.finish_probe(scope=scope, probe_id=scripted.probe_id,
                       findings=findings(transport="scripted"), now=_now())
    with pytest.raises(ConflictError, match="非现场通道"):
        service.approve(scope=scope, provider_version_id=record.provider_version_id,
                        probe_id=scripted.probe_id, actor="user:boss", now=_now())

    # 拿别人版本的探测来顶：读不到，404。
    other_tenant = _tenant()
    _, other_store, other_scope, _ = harness(unified_mysql, other_tenant)
    with pytest.raises(ResourceNotFoundError):
        service.approve(scope=scope, provider_version_id=record.provider_version_id,
                        probe_id=uuid4().hex, actor="user:boss", now=_now())
    assert other_store.list_probes(scope=other_scope, provider_id="eda-acme",
                                   provider_version_id=record.provider_version_id) == ()

    live = store.start_probe(
        scope=scope, tenant_id=tenant, provider_id="eda-acme",
        provider_version_id=record.provider_version_id, actor=ACTOR, now=_now(),
    )
    store.finish_probe(scope=scope, probe_id=live.probe_id, findings=findings(), now=_now())
    active = service.approve(scope=scope, provider_version_id=record.provider_version_id,
                             probe_id=live.probe_id, actor="user:boss", now=_now())
    assert active.status is ProviderStatus.ACTIVE
    assert active.source_probe_id == live.probe_id
    assert [str(item) for item in active.granted_stages] == ["simulation"]
    # 批准是幂等的：同一条探测再来一次不会追加版本、不会改摘要。
    again = service.approve(scope=scope, provider_version_id=record.provider_version_id,
                            probe_id=live.probe_id, actor="user:boss", now=_now())
    assert again.provider_version_id == active.provider_version_id
    assert again.version == active.version
    assert len(store.list_versions(scope=scope, tenant_id=tenant)) == 1


def test_status_transitions_are_compared_and_swapped(unified_mysql: UnifiedMySQLFixture) -> None:
    """启停走 CAS：预期的当前状态被别人改过就撞墙，不静默覆盖。"""

    tenant = _tenant()
    service, _, scope, _ = harness(unified_mysql, tenant)
    record, _ = service.register(
        scope=scope, tenant_id=tenant, provider_id="eda-acme", spec=spec(),
        actor=ACTOR, now=_now(),
    )
    vid = record.provider_version_id
    blocked = service.transition(scope=scope, provider_version_id=vid,
                                 status=ProviderStatus.BLOCKED, actor=ACTOR, now=_now())
    assert blocked.status is ProviderStatus.BLOCKED
    with pytest.raises(ConflictError, match="已被他人修改"):
        service.transition(scope=scope, provider_version_id=vid, status=ProviderStatus.DISABLED,
                           actor=ACTOR, now=_now(), expected_status=ProviderStatus.PENDING)
    disabled = service.transition(scope=scope, provider_version_id=vid,
                                 status=ProviderStatus.DISABLED, actor=ACTOR, now=_now())
    assert disabled.status is ProviderStatus.DISABLED
    # 停用/归档的版本不再发起探测：这条线在写 running 行之前就挡住。
    with pytest.raises(ConflictError, match="不再探测"):
        service.start_connection_test(scope=scope, tenant_id=tenant, provider_id="eda-acme",
                                      provider_version_id=vid, actor=ACTOR, now=_now())


def test_bindable_gate_rechecks_stage_and_endpoint(unified_mysql: UnifiedMySQLFixture) -> None:
    """绑定前复核：没批准过的阶段、被撤销的端点、没桥的部署，一律不许发起执行。"""

    tenant = _tenant()
    service, _, scope, _ = harness(unified_mysql, tenant)
    _, _, _, provider_version_id = approved_provider(unified_mysql, tenant)
    assert service.require_bindable(scope=scope, provider_version_id=provider_version_id,
                                    stage=STAGE, now=_now()).provider_version_id == provider_version_id
    with pytest.raises(ConflictError, match="未批准该阶段能力"):
        service.require_bindable(scope=scope, provider_version_id=provider_version_id,
                                 stage=StageKind.FORMAL, now=_now())

    protocols = ProtocolStore(unified_mysql.database)
    revoked = protocols.get_endpoint(scope=scope, endpoint_id=ENDPOINT_ID)
    assert revoked is not None
    protocols.save_endpoint(revoked.model_copy(update={"state": EndpointState.REVOKED}))
    with pytest.raises(ConflictError, match="未生效或已过期"):
        service.require_bindable(scope=scope, provider_version_id=provider_version_id,
                                 stage=STAGE, now=_now())
    with pytest.raises(ConflictError):
        service.execution_context(scope=scope, provider_version_id=provider_version_id,
                                  stage=STAGE, now=_now())


def test_stale_probes_are_harvested_as_lost(unified_mysql: UnifiedMySQLFixture) -> None:
    """卡住的 running 行必须能被收割成终态，否则 provider 永远停在「探测中」。"""

    tenant = _tenant()
    _, store, scope, _ = harness(unified_mysql, tenant)
    record = raw_version(store, scope, tenant)
    stuck = store.start_probe(
        scope=scope, tenant_id=tenant, provider_id="eda-acme",
        provider_version_id=record.provider_version_id, actor=ACTOR,
        now=_now() - timedelta(hours=2),
    )
    assert store.reap_stale_probes(scope=scope, now=_now()) == 1
    assert store.get_probe(scope=scope, probe_id=stuck.probe_id).state is ProbeState.FAILED
    # 收割过了就不再重复计数。
    assert store.reap_stale_probes(scope=scope, now=_now()) == 0
    with pytest.raises(InvalidRequestError):
        store.reap_stale_probes(scope=scope, now=_now(), deadline_s=0)


# --------------------------------------------------------- 执行身份与唯一键


@dataclass(frozen=True)
class Parent:
    """一组真实父行：一个隔离作用域里的真实 Run + 已批准 provider 版本。

    执行行的 ``run_id`` / ``provider_version_id`` 都是外键，所以必须走真实的 Run
    创建与 provider 批准链，不能拿随机串当父行。而恢复扫描、租约过期计数都按
    ``scope_key`` 聚合，所以每组断言单独要一个 ``Parent``：共享作用域会让别处
    留下的进行中执行把计数搅浑。
    """

    database: PlatformDatabase
    store: RemoteExecutionStore
    scope: ResourceScope
    run_id: str
    provider_version_id: str


def new_parent(opened: UnifiedMySQLFixture) -> Parent:
    """新开一个隔离作用域，并把执行行的两个外键父行都当真实行铺好。

    治理事实（端点、注册条目、provider 版本）只能落在团队/项目级，而
    ``Fixture`` 的 Run 在工作区级，所以这里用**每用例唯一的项目级作用域**：
    既让端点能登记，又让恢复扫瞄与租约计数互相不串台。``run_id`` 只取存
    在性（它是外键目标），不要求与执行行同作用域——存储层本来也不校这一条。
    """

    fx = Fixture.create(opened)
    scope = ResourceScope.project_scope(fx.scope.tenant, f"edx{uuid4().hex[:18]}")
    provider_id = f"eda-{uuid4().hex}"
    _, _, _, provider_version_id = approved_provider(
        opened, scope.tenant, scope=scope, provider_id=provider_id,
    )
    return Parent(
        database=opened.database, store=RemoteExecutionStore(opened.database),
        scope=scope, run_id=fx.submit(f"edx-{uuid4().hex[:16]}").run.run_id,
        provider_version_id=provider_version_id,
    )


@pytest.fixture(scope="module")
def parents(unified_mysql: UnifiedMySQLFixture) -> Iterator[Callable[[], Parent]]:
    """父行工厂：一条库跑完整组用例（容器起停比用例贵），作用域由用例自取。"""

    yield lambda: new_parent(unified_mysql)


@pytest.fixture
def parent(parents: Callable[[], Parent]) -> Parent:
    return parents()


def identity(key: str = "edx-idempotency-0001") -> SubmitIdentity:
    return SubmitIdentity(
        design="counter", top="counter_top", entry_file="counter.sv",
        idempotency_key=key, timeout_s=600.0, expected_tests=12,
    )


def begin(parent: Parent, **overrides: object):
    """一次常规登记；默认字段与 attempt 身份自洽，要构造冲突时改 overrides。"""

    attempt = str(overrides.pop("attempt", None) or uuid4().hex)
    kwargs: dict[str, Any] = {
        "scope": parent.scope,
        "run_id": parent.run_id,
        "stage_id": "simulation",
        "attempt_id": attempt,
        "provider_version_id": parent.provider_version_id,
        "identity": identity(),
        "input_digest": _digest("input"),
        "attempt_identity": _digest(attempt),
        "fencing_token": 1,
        "now": _now(),
    }
    kwargs.update(overrides)
    return parent.store.begin(**kwargs)


def started(parent: Parent, **overrides: object) -> tuple[ResourceScope, RemoteExecutionRecord]:
    """登记并返回 ``(作用域, 执行行)``：后续用例几乎都需要这两个。"""

    record, created = begin(parent, **overrides)
    assert created is True
    return record.scope, record


def remote_receipt(record: RemoteExecutionRecord, *, kind: str = "query",
                   outcome: AdapterStatus = AdapterStatus.OK, job: str | None = JOB,
                   tool: ReceiptTool | None = None, evidence: str | None = None,
                   evidence_ref: str | None = None,
                   detail: str = "集成测试留痕") -> RemoteProviderReceipt:
    return RemoteProviderReceipt(
        transport=TRANSPORT_REMOTE, kind=kind,  # type: ignore[arg-type]
        outcome=outcome, occurred_at=_now(), detail=detail,
        execution_id=record.execution_id, provider_version_id=record.provider_version_id,
        remote_job_id=job, input_digest=record.input_digest,
        attempt_identity=record.attempt_identity,
        tool=tool, evidence_digest=evidence, evidence_ref=evidence_ref,
    )


def receipt_tool() -> ReceiptTool:
    """回执里回显的工具身份；与探测回填的 :class:`DiscoveredTool` 同形但更严。"""

    return ReceiptTool(name="vcs", version="U-2023.03", adapter="cocotb", parser="results-xml")


def append(parent: Parent, record: RemoteExecutionRecord, receipt: RemoteProviderReceipt,
           *, scope: ResourceScope | None = None) -> ExecutionReceiptRow:
    return parent.store.append_receipt(
        scope=scope or record.scope, execution_id=record.execution_id, receipt=receipt,
        request_digest=_digest("req"), response_digest=_digest("res"), actor=ACTOR,
    )


def count_rows(db: PlatformDatabase, table: str, column: str, value: str) -> int:
    with db.connection() as conn:
        row = db.fetch_one(conn, f"SELECT COUNT(*) AS n FROM {table} WHERE {column}=%s", (value,))
    return 0 if row is None else int(row["n"])


def test_begin_refuses_half_identity(parent: Parent) -> None:
    """入口先把形不对的东西拦下：摘要不是 sha256、fence 不为正、身份列超长。"""

    with pytest.raises(InvalidRequestError, match="sha256"):
        begin(parent, input_digest="nope")
    with pytest.raises(InvalidRequestError, match="sha256"):
        begin(parent, attempt_identity="sha256:short")
    with pytest.raises(InvalidRequestError, match="fencing_token"):
        begin(parent, fencing_token=0)
    with pytest.raises(InvalidRequestError):
        begin(parent, stage_id="x" * 65)


def test_begin_requires_real_parents_on_the_foreign_keys(parent: Parent) -> None:
    """外键就是最后的门：飘一个不存在的 provider 版本或 Run 进去，写不进去。"""

    ghost_provider = uuid4().hex
    ghost_run = uuid4().hex
    with pytest.raises(StorageBackendError):
        begin(parent, provider_version_id=ghost_provider)
    with pytest.raises(StorageBackendError):
        begin(parent, run_id=ghost_run)
    # 两次失败都没留下脏行：FK 拦下的是整个 INSERT，不是半写。
    with parent.database.connection() as conn:
        rows = parent.database.fetch_all(
            conn,
            "SELECT execution_id FROM platform_remote_executions "
            "WHERE provider_version_id=%s OR run_id=%s",
            (ghost_provider, ghost_run),
        )
    assert not rows


def test_one_attempt_never_becomes_two_jobs_even_under_concurrency(parent: Parent) -> None:
    """方案 §5.4 第 164 行的硬规定：同 attempt 重读只回放，并发也插不出第 2 行。"""

    scope = parent.scope
    attempt = uuid4().hex
    shared: dict[str, Any] = {"scope": scope, "run_id": parent.run_id,
                              "stage_id": "simulation", "attempt_id": attempt,
                              "provider_version_id": parent.provider_version_id,
                              "identity": identity(), "input_digest": _digest("input"),
                              "attempt_identity": _digest(attempt), "fencing_token": 1,
                              "now": _now()}
    first, created = parent.store.begin(**shared)
    assert created is True
    replay, again = parent.store.begin(**shared)
    assert again is False
    assert replay.execution_id == first.execution_id

    results: list[Any] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(3)

    def racer() -> None:
        try:
            barrier.wait(timeout=10)
            results.append(parent.store.begin(**shared))
        except BaseException as exc:  # noqa: BLE001 - 线程要把异常带回主线程断言
            errors.append(exc)

    threads = [threading.Thread(target=racer, daemon=True) for _ in range(2)]
    for item in threads:
        item.start()
    barrier.wait(timeout=10)
    for item in threads:
        item.join(timeout=20)
    assert not errors, errors
    assert len(results) == 2
    assert all(row.execution_id == first.execution_id for row, _ in results)
    assert count_rows(parent.database, "platform_remote_executions", "attempt_id", attempt) == 1


def test_replay_rejects_a_different_identity_for_the_same_attempt(parent: Parent) -> None:
    """同一 attempt 改投别的版本 / 偷换输入 / 拿着旧 fence：全部拒。"""

    record, _ = begin(parent)
    scope = record.scope
    attempt = record.attempt_id

    def retry(**overrides: object):  # noqa: ANN202 - 局部闭包，形状与 begin 一致
        kwargs: dict[str, Any] = {
            "scope": scope, "run_id": parent.run_id, "stage_id": "simulation",
            "attempt_id": attempt, "provider_version_id": parent.provider_version_id,
            "identity": identity(), "input_digest": record.input_digest,
            "attempt_identity": record.attempt_identity,
            "fencing_token": record.fencing_token, "now": _now(),
        }
        kwargs.update(overrides)
        return parent.store.begin(**kwargs)

    same, created = retry()
    assert created is False and same.execution_id == record.execution_id
    with pytest.raises(ConflictError, match="改投"):
        retry(provider_version_id=uuid4().hex)
    with pytest.raises(ArtifactIntegrityError, match="不一致"):
        retry(input_digest=_digest("别的输入"))
    with pytest.raises(ArtifactIntegrityError, match="不一致"):
        retry(attempt_identity=_digest("别的身份"))
    with pytest.raises(ConflictError, match="fence"):
        retry(fencing_token=record.fencing_token + 1)


def test_execution_row_survives_the_round_trip(parent: Parent) -> None:
    """读回的执行行必须能自证：幂等键摘要、提交正文、状态与时间三者互洽。"""

    key = "edx-idem-roundtrip"
    record, _ = begin(parent, identity=identity(key))
    fresh = parent.store.require(scope=record.scope, execution_id=record.execution_id)
    assert fresh.idempotency_key_sha256 == digest_idempotency_key(key)
    assert fresh.identity.idempotency_key == key
    assert fresh.identity.payload()["design"] == "counter"
    assert fresh.state is ExecutionState.SUBMITTED
    assert fresh.transport == TRANSPORT_REMOTE
    assert fresh.remote_job_id is None and fresh.finished_at is None
    assert fresh.needs_reconcile is False
    assert fresh.terminal is False
    # 同作用域里的另一个租户拿不到它。
    assert parent.store.get(scope=ResourceScope.tenant_scope(_tenant()),
                            execution_id=fresh.execution_id) is None
    assert parent.store.find_by_attempt(scope=record.scope, attempt_id=record.attempt_id)
    assert parent.store.list_for_run(scope=record.scope, run_id=record.run_id,
                                    stage_id="simulation")
    with pytest.raises(InvalidRequestError):
        parent.store.list_for_run(scope=record.scope, run_id=record.run_id, limit=0)


def test_remote_job_identity_is_written_exactly_once(parent: Parent) -> None:
    """``remote_job_id`` 回写只允许一次：同值幂等、异值冲突、fence 不对就拒。"""

    scope, record = started(parent)
    once = parent.store.attach_job(scope=scope, execution_id=record.execution_id,
                                   remote_job_id=JOB, fencing_token=1, now=_now())
    assert once.remote_job_id == JOB
    again = parent.store.attach_job(scope=scope, execution_id=record.execution_id,
                                    remote_job_id=JOB, fencing_token=1, now=_now())
    assert again.execution_id == record.execution_id
    with pytest.raises(ConflictError, match="别的远程作业"):
        parent.store.attach_job(scope=scope, execution_id=record.execution_id,
                                remote_job_id="job-other", fencing_token=1, now=_now())
    with pytest.raises(ConflictError, match="fence"):
        parent.store.attach_job(scope=scope, execution_id=record.execution_id,
                                remote_job_id="job-x", fencing_token=7, now=_now())
    assert parent.store.find_by_job(scope=scope, provider_version_id=record.provider_version_id,
                                    remote_job_id=JOB).execution_id == record.execution_id
    with pytest.raises(InvalidRequestError):
        parent.store.attach_job(scope=scope, execution_id=record.execution_id,
                                remote_job_id="  ", fencing_token=1, now=_now())


# ------------------------------------------------------------------ 状态机


def test_advance_is_guarded_by_fence_and_the_state_machine(parent: Parent) -> None:
    """推进只能沿允许的路径、只能由当前 fence 的 Worker 发起；越界就撞墙。"""

    scope, record = started(parent)
    eid = record.execution_id
    with pytest.raises(ConflictError, match="fence"):
        parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.RUNNING,
                             fencing_token=9, now=_now())
    # submitted 直接跳到 succeeded：路径不存在，也不允许没作业身份就声称成功。
    with pytest.raises(ConflictError, match="不允许的状态迁移"):
        parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.SUCCEEDED,
                             fencing_token=1, outcome=AdapterStatus.OK,
                             result_digest=_digest("files"), now=_now())
    running = parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.RUNNING,
                                   outcome=AdapterStatus.OK, fencing_token=1, now=_now())
    assert running.state is ExecutionState.RUNNING
    assert running.finished_at is None
    collecting = parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.COLLECTING,
                                      fencing_token=1, now=_now())
    assert collecting.state is ExecutionState.COLLECTING
    # 同一结论重复推进是幂等的，不刷时间戳也不报错。
    same = parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.COLLECTING,
                                fencing_token=1, now=_now())
    assert same.updated_at == collecting.updated_at
    # 收尾阶段只能向前：倒退回 running 不在 COLLECTING 的允许集合里。
    with pytest.raises(ConflictError, match="不允许的状态迁移"):
        parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.RUNNING,
                             outcome=AdapterStatus.OK, fencing_token=1, now=_now())
    with pytest.raises(InvalidRequestError, match="没有远程作业身份"):
        parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.SUCCEEDED,
                             outcome=AdapterStatus.OK, result_digest=_digest("files"),
                             fencing_token=1, now=_now())
    parent.store.attach_job(scope=scope, execution_id=eid, remote_job_id=JOB,
                            fencing_token=1, now=_now())
    with pytest.raises(InvalidRequestError, match="结果摘要"):
        parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.SUCCEEDED,
                             outcome=AdapterStatus.OK, fencing_token=1, now=_now())
    with pytest.raises(InvalidRequestError, match="结论为 ok"):
        parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.SUCCEEDED,
                             outcome=AdapterStatus.UNCERTAIN, result_digest=_digest("files"),
                             fencing_token=1, now=_now())


def test_terminal_rows_cannot_be_reopened(parent: Parent) -> None:
    """终态不可回退（方案 §7.2）：迟到的结论只能另开回执，改不了状态。"""

    scope, record = started(parent)
    eid = record.execution_id
    parent.store.attach_job(scope=scope, execution_id=eid, remote_job_id=JOB, fencing_token=1,
                            now=_now())
    parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.COLLECTING,
                         fencing_token=1, now=_now())
    done = parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.SUCCEEDED,
                                outcome=AdapterStatus.OK, result_digest=_digest("files"),
                                fencing_token=1, now=_now())
    assert done.terminal is True and done.finished_at is not None
    with pytest.raises(ConflictError, match="终态"):
        parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.FAILED,
                             outcome=AdapterStatus.FAILED, fencing_token=1, now=_now())
    with pytest.raises(ConflictError, match="终结"):
        parent.store.attach_job(scope=scope, execution_id=eid, remote_job_id="job-2",
                                fencing_token=1, now=_now())
    # 同一个 succeeded 再推一次是回放，不会被上面的拒绝误伤。
    assert parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.SUCCEEDED,
                                outcome=AdapterStatus.OK, result_digest=_digest("files"),
                                fencing_token=1, now=_now()).state is ExecutionState.SUCCEEDED


# ------------------------------------------------------------------ 回执


def test_receipt_seq_is_unique_and_survives_concurrent_workers(parent: Parent) -> None:
    """两个 Worker 同时追加：要么拿到不同序号，要么撞唯一键；绝不重号也不丢行。"""

    scope, record = started(parent)
    eid = record.execution_id
    parent.store.attach_job(scope=scope, execution_id=eid, remote_job_id=JOB, fencing_token=1,
                            now=_now())
    barrier = threading.Barrier(3)
    seqs: list[int] = []
    errors: list[BaseException] = []

    def racer(tag: str) -> None:
        try:
            barrier.wait(timeout=10)
            row = append(parent, record, remote_receipt(record, detail=f"worker {tag}"))
            seqs.append(row.seq)
        except BaseException as exc:  # noqa: BLE001 - 异常带回主线程，线程序里断言不可靠
            errors.append(exc)

    threads = [threading.Thread(target=racer, args=(str(index),), daemon=True) for index in range(2)]
    for item in threads:
        item.start()
    barrier.wait(timeout=10)
    for item in threads:
        item.join(timeout=20)
    # 父行是 FOR UPDATE 锁住的，两个 Worker 必然被串行化：既不会重号也不会失败。
    assert not errors, errors
    assert sorted(seqs) == [1, 2]
    rows = parent.store.list_receipts(scope=scope, execution_id=eid, limit=50)
    assert sorted(row.seq for row in rows) == list(range(1, len(rows) + 1))
    assert len({row.seq for row in rows}) == len(rows)
    assert count_rows(parent.database, "platform_execution_receipts", "execution_id", eid) == len(rows)


def test_receipt_parent_guard_blocks_every_cross_reference(parent: Parent) -> None:
    """回执必须挂在自己那条执行上：跨执行、跨作业、跨通道、无作业就留痕，全拒。"""

    scope, record = started(parent)
    _, other = started(parent)
    with pytest.raises(ConflictError, match="submit/recover"):
        append(parent, record, remote_receipt(record, kind="cancel"))
    # 还没有作业身份时 submit / recover 是仅有的两个可以留痕的动作。
    assert append(parent, record, remote_receipt(record, kind="submit", job=None)).seq == 1
    assert append(parent, record, remote_receipt(record, kind="recover", job=None)).seq == 2

    forged = remote_receipt(record, job="job-别人").model_copy(update={"execution_id": other.execution_id})
    with pytest.raises(InvalidRequestError, match="父行不符"):
        append(parent, record, forged)
    parent.store.attach_job(scope=scope, execution_id=record.execution_id, remote_job_id=JOB,
                            fencing_token=1, now=_now())
    with pytest.raises(ConflictError, match="别的远程作业"):
        append(parent, record, remote_receipt(record, job="job-别人"))
    with pytest.raises(ArtifactIntegrityError, match="provider 版本"):
        append(parent, record, remote_receipt(record).model_copy(
            update={"provider_version_id": uuid4().hex}))
    with pytest.raises(ArtifactIntegrityError, match="输入摘要"):
        append(parent, record, remote_receipt(record).model_copy(
            update={"input_digest": _digest("别的输入")}))
    # 别人作用域里的同一个 execution_id 查不到，存不进去。
    with pytest.raises(ResourceNotFoundError):
        append(parent, record, remote_receipt(record),
               scope=ResourceScope.tenant_scope(_tenant()))


def test_local_container_receipt_does_not_belong_to_remote_executions(parent: Parent) -> None:
    """方案 §5.4 第 165 行：本地容器回执不进远程执行表，身份只能来自容器台账。"""

    scope, record = started(parent)
    local = LocalContainerReceipt(
        transport=TRANSPORT_LOCAL, kind="collect", outcome=AdapterStatus.OK,
        occurred_at=_now(), detail="本地容器", container_execution_id="cc" * 16,
        image_id="sha256:bundle", command_key="verilator-sim", trace_sha256=_digest("trace"),
        evidence_digest=_digest("xml"), tool=receipt_tool(),
    )
    with pytest.raises(InvalidRequestError, match="本地容器回执"):
        parent.store.append_receipt(scope=scope, execution_id=record.execution_id, receipt=local,
                                    request_digest=_digest("req"), response_digest=_digest("res"),
                                    actor=ACTOR)
    assert parent.store.list_receipts(scope=scope, execution_id=record.execution_id) == ()
    # 台账为空就是空：存储层不会编一个容器身份出来。
    assert parent.store.container_ledger(scope=scope, attempt_id=record.attempt_id) == ()


def test_receipt_readback_detects_a_rewritten_payload(parent: Parent) -> None:
    """落库后的正文被旁路改掉，读回必须报完整性事故，不能安静返回假结论。"""

    scope, record = started(parent)
    eid = record.execution_id
    tool = receipt_tool()
    row = append(parent, record, remote_receipt(record, kind="submit", job=None))
    assert row.payload_checksum == text_bundle_digest(row.payload())
    assert row.receipt.transport == TRANSPORT_REMOTE
    assert parent.store.find_receipt(scope=scope, execution_id=eid, seq=row.seq).receipt_id == row.receipt_id

    # 带工具身份的查询回执：证据摘要必须同时归因到具体作业与具体工具。
    parent.store.attach_job(scope=scope, execution_id=eid, remote_job_id=JOB, fencing_token=1,
                            now=_now())
    proven = append(parent, record,
                    remote_receipt(record, kind="query", tool=tool, evidence=_digest("logfile")))
    assert proven.seq == 2 and proven.receipt.tool == tool
    assert proven.receipt.evidence_digest == _digest("logfile")

    tampered = dict(row.payload())
    tampered["detail"] = "这段正文被旁路改写过了"
    with parent.database.transaction() as conn:
        parent.database.execute(
            conn, "UPDATE platform_execution_receipts SET payload_json=%s WHERE receipt_id=%s",
            (json.dumps(tampered, ensure_ascii=False, sort_keys=True), row.receipt_id),
        )
    with pytest.raises(ArtifactIntegrityError, match="payload_checksum"):
        parent.store.list_receipts(scope=scope, execution_id=eid)
    with pytest.raises(InvalidRequestError):
        parent.store.list_receipts(scope=scope, execution_id=eid, kind="unknown-kind")


def test_receipt_requires_an_existing_execution(parent: Parent) -> None:
    """回执的 ``execution_id`` 是外键：挂在不存在的执行上直接失败。"""

    scope, record = started(parent)
    ghost = record.execution_id[:-4] + "dead"
    with pytest.raises(ResourceNotFoundError):
        parent.store.append_receipt(
            scope=scope, execution_id=ghost, receipt=remote_receipt(record),
            request_digest=_digest("req"), response_digest=_digest("res"), actor=ACTOR,
        )
    with pytest.raises(InvalidRequestError, match="sha256"):
        parent.store.append_receipt(
            scope=scope, execution_id=record.execution_id, receipt=remote_receipt(record),
            request_digest="nope", response_digest=_digest("res"), actor=ACTOR,
        )


# ------------------------------------------------------------------ 租约


def take_lease(parent: Parent, execution_id: str, *, worker: str = "worker-a",
               session: str | None = None, fence: int | None = None,
               ttl_s: int = 3600, now: datetime | None = None) -> ExecutionLease:
    """取租约的简写；``session`` 不给就换新会话，用来构造「已被别人拿着」。"""

    return parent.store.acquire_lease(
        scope=parent.scope, execution_id=execution_id, worker_id=worker,
        session_id=session or uuid4().hex, expected_fence=fence, ttl_s=ttl_s,
        now=now or _now(),
    )


def test_lease_takeover_bumps_the_fence_and_voids_the_old_worker(parent: Parent) -> None:
    """同一个远程作业只能有人收尾：接管就涨 fence，旧 Worker 此后句句落空。"""

    scope, record = started(parent)
    eid = record.execution_id
    session_a = uuid4().hex
    first = take_lease(parent, eid, session=session_a, ttl_s=60)
    assert first.fencing_token == 1
    assert first.state is LeaseState.HELD and first.released_at is None
    assert first.run_id == record.run_id and first.attempt_id == record.attempt_id
    # 同一会话重复取是续期，不能把 fence 涨成“连自己也失效”。
    assert take_lease(parent, eid, session=session_a, ttl_s=60).fencing_token == 1
    with pytest.raises(ConflictError, match="其他会话"):
        take_lease(parent, eid)

    later = _now() + timedelta(minutes=30)
    assert parent.store.expire_leases(scope=scope, now=later) == 1
    session_b = uuid4().hex
    bumped = take_lease(parent, eid, worker="worker-b", session=session_b, fence=1)
    assert bumped.fencing_token == 2
    assert parent.store.require(scope=scope, execution_id=eid).fencing_token == 2
    # 旧持有者手里的三个动作全部依赖 fence，此时只能撞墙。
    with pytest.raises(ConflictError, match="fence"):
        parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.RUNNING,
                             fencing_token=1, now=_now())
    with pytest.raises(ConflictError, match="不属于该会话"):
        parent.store.heartbeat_lease(scope=scope, execution_id=eid, session_id=session_a,
                                     fencing_token=1, now=_now())
    with pytest.raises(ConflictError, match="fence"):
        parent.store.release_lease(scope=scope, execution_id=eid, session_id=session_a,
                                   fencing_token=1, now=_now())

    freed = parent.store.release_lease(scope=scope, execution_id=eid, session_id=session_b,
                                       fencing_token=2, now=_now())
    assert freed.state is LeaseState.RELEASED and freed.released_at is not None
    # 同一会话再释放是幂等的，不会被误判成“别人在放手”。
    assert parent.store.release_lease(scope=scope, execution_id=eid, session_id=session_b,
                                      fencing_token=2, now=_now()).state is LeaseState.RELEASED
    # 心跳只认当前持有者，不能拿来给别人续命。
    with pytest.raises(ConflictError, match="不属于该会话"):
        parent.store.heartbeat_lease(scope=scope, execution_id=eid, session_id=uuid4().hex,
                                     fencing_token=2, now=_now())


def test_leases_reject_bad_labels_and_finished_executions(parent: Parent) -> None:
    """租约不接受随意标签，也不给已终结的作业留排他权。"""

    scope, record = started(parent)
    eid = record.execution_id
    with pytest.raises(InvalidRequestError, match="ttl_s"):
        take_lease(parent, eid, ttl_s=0)
    with pytest.raises(InvalidRequestError, match="十六进制"):
        take_lease(parent, eid, session="zz-not-hex")
    with pytest.raises(InvalidRequestError, match="worker_id"):
        take_lease(parent, eid, worker="w" * 200)
    with pytest.raises(ConflictError, match="fence"):
        take_lease(parent, eid, fence=9)

    session = uuid4().hex
    take_lease(parent, eid, session=session)
    parent.store.attach_job(scope=scope, execution_id=eid, remote_job_id=JOB,
                            fencing_token=1, now=_now())
    parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.RUNNING,
                         fencing_token=1, now=_now())
    parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.CANCELLED,
                         fencing_token=1, now=_now())
    with pytest.raises(ConflictError, match="已终结"):
        take_lease(parent, eid, session=uuid4().hex)
    with pytest.raises(InvalidRequestError, match="released/expired"):
        parent.store.release_lease(scope=scope, execution_id=eid, session_id=session,
                                   fencing_token=1, state=LeaseState.HELD, now=_now())


def test_finishing_the_execution_frees_the_lease_immediately(parent: Parent) -> None:
    """收尾即释放：不靠超时自然过期，避免别的 Worker 在同一条作业上重叠。"""

    scope, record = started(parent)
    eid = record.execution_id
    session = uuid4().hex
    take_lease(parent, eid, session=session)
    parent.store.attach_job(scope=scope, execution_id=eid, remote_job_id=JOB,
                            fencing_token=1, now=_now())
    parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.RUNNING,
                         fencing_token=1, now=_now())
    parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.COLLECTING,
                         fencing_token=1, now=_now())
    parent.store.advance(scope=scope, execution_id=eid, state=ExecutionState.SUCCEEDED,
                         outcome=AdapterStatus.OK, result_digest=_digest("files"),
                         fencing_token=1, now=_now())
    done = parent.store.get_lease(scope=scope, execution_id=eid)
    assert done is not None and done.state is LeaseState.RELEASED
    assert done.released_at is not None
    # 释放后不再计入过期收割，也不会被恢复扫瞄算成“还攒在别人手里”。
    future = _now() + timedelta(days=1)
    assert parent.store.expire_leases(scope=scope, now=future) == 0
    assert parent.store.open_executions(scope=scope, now=future) == ()


def test_expire_leases_stays_inside_the_requesting_scope(parents: Callable[[], Parent]) -> None:
    """过期判定按作用域执行：别的租户的过期租约不会被这次扫改写。"""

    ours, theirs = parents(), parents()
    _, mine = started(ours)
    _, foreign = started(theirs)
    take_lease(ours, mine.execution_id, ttl_s=1)
    take_lease(theirs, foreign.execution_id, ttl_s=1)
    later = _now() + timedelta(minutes=5)
    assert ours.store.expire_leases(scope=ours.scope, now=later) == 1
    trapped = theirs.store.get_lease(scope=theirs.scope, execution_id=foreign.execution_id)
    assert trapped is not None and trapped.state is LeaseState.HELD
    assert theirs.store.expire_leases(scope=theirs.scope, now=later) == 1


# ------------------------------------------------------------------ 恢复扫瞄


def test_open_executions_hints_reproduce_the_stored_facts(parent: Parent) -> None:
    """四种提示全部来自落库列，不是猜远程状态。"""

    scope, submitted = started(parent)     # 还没有作业身份 → 先回查
    _, running = started(parent)           # 有作业且在跑 → 先查状态
    _, collecting = started(parent)        # 证据在上路 → 继续收集
    _, held = started(parent)              # 别人攒着租约 → 先停手
    _, finished = started(parent)          # 终态 → 不列出
    _, stalled = started(parent)           # 结果未定且无作业 → 回查
    drift = _now() + timedelta(seconds=5)
    for item in (running, collecting, held, finished):
        parent.store.attach_job(scope=scope, execution_id=item.execution_id,
                                remote_job_id=f"job-{item.attempt_id}", fencing_token=1,
                                now=drift)
    for item in (running, collecting, held, finished):
        parent.store.advance(scope=scope, execution_id=item.execution_id,
                             state=ExecutionState.RUNNING, fencing_token=1, now=drift)
    for item in (collecting, finished):
        parent.store.advance(scope=scope, execution_id=item.execution_id,
                             state=ExecutionState.COLLECTING, fencing_token=1, now=drift)
    parent.store.advance(scope=scope, execution_id=finished.execution_id,
                         state=ExecutionState.SUCCEEDED, outcome=AdapterStatus.OK,
                         result_digest=_digest("files"), fencing_token=1, now=drift)
    parent.store.advance(scope=scope, execution_id=stalled.execution_id,
                         state=ExecutionState.UNCERTAIN, fencing_token=1, now=drift)
    assert parent.store.require(scope=scope,
                                execution_id=stalled.execution_id).needs_reconcile is True
    holder = "f" * 32
    take_lease(parent, held.execution_id, session=holder, ttl_s=3600, now=drift)

    moment = drift + timedelta(seconds=30)
    hints = {hint.execution.execution_id: hint
             for hint in parent.store.open_executions(scope=scope, now=moment,
                                                      exclude_session="a" * 32)}
    assert set(hints) == {submitted.execution_id, running.execution_id, collecting.execution_id,
                          held.execution_id, stalled.execution_id}
    assert hints[submitted.execution_id].action == "reconcile"
    assert hints[stalled.execution_id].action == "reconcile"
    assert hints[running.execution_id].action == "query"
    assert hints[collecting.execution_id].action == "collect"
    assert hints[held.execution_id].action == "stop"
    assert holder in hints[held.execution_id].reason
    # 自己就是持有者时不再说“停手”，回到正常的 query。
    own = {hint.execution.execution_id: hint.action
           for hint in parent.store.open_executions(scope=scope, now=moment,
                                                    exclude_session=holder)}
    assert own[held.execution_id] == "query"
    # 只算“真的静默够了”的行：阈值抬到 60s 后这一批还没满龄。
    assert parent.store.open_executions(scope=scope, now=moment, older_than_s=60) == ()
    assert len(parent.store.open_executions(scope=scope, now=moment, limit=2)) == 2
    with pytest.raises(InvalidRequestError):
        parent.store.open_executions(scope=scope, now=moment, limit=0)
    with pytest.raises(InvalidRequestError):
        parent.store.open_executions(scope=scope, now=moment, older_than_s=-1)


# ------------------------------------------------------------------ 容器台账


def _insert_ledger_row(parent: Parent, attempt_id: str, ordinal: int, command_key: str) -> str:
    """写一行真实容器台账（模拟统一调度落库），返回容器执行 id。"""

    container = uuid4().hex
    with parent.database.transaction() as conn:
        parent.database.execute(
            conn,
            "INSERT INTO platform_unified_tool_executions "
            "(attempt_id,ordinal,scope_key,run_id,job_id,fencing_token,session_id,worker_id,"
            "container_execution_id,command_key,image_id,trace_sha256,call_json) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (attempt_id, ordinal, parent.scope.scope_key, parent.run_id, uuid4().hex, 1,
             uuid4().hex, "worker-local", container, command_key, "sha256:toolchain-bundle",
             _digest(f"trace-{ordinal}"), json.dumps({"argv": [command_key]})),
        )
    return container


def test_container_ledger_reports_only_real_container_calls(parent: Parent) -> None:
    """本地回执的唯一身份来源：台账没写就是没跑过，写了就按调用序原样读回。"""

    scope, record = started(parent)
    assert parent.store.container_ledger(scope=scope, attempt_id=record.attempt_id) == ()
    first = _insert_ledger_row(parent, record.attempt_id, 2, "verilator-lint")
    second = _insert_ledger_row(parent, record.attempt_id, 1, "verilator-sim")
    ledger = parent.store.container_ledger(scope=scope, attempt_id=record.attempt_id)
    assert [row["ordinal"] for row in ledger] == [1, 2]
    assert [row["container_execution_id"] for row in ledger] == [second, first]
    assert [row["command_key"] for row in ledger] == ["verilator-sim", "verilator-lint"]
    assert ledger[0]["trace_sha256"] == _digest("trace-1")
    assert ledger[0]["image_id"] == "sha256:toolchain-bundle"
    # 别的 attempt 不串台：台账按 (scope_key, attempt_id) 取。
    assert parent.store.container_ledger(scope=scope, attempt_id=uuid4().hex) == ()
    # 即使拿到了真实台账身份，本地回执也进不了远程执行表。
    local = LocalContainerReceipt(
        transport=TRANSPORT_LOCAL, kind="collect", outcome=AdapterStatus.OK,
        occurred_at=_now(), detail="来自台账的本地回执",
        container_execution_id=ledger[0]["container_execution_id"],
        image_id=ledger[0]["image_id"], command_key=ledger[0]["command_key"],
        trace_sha256=ledger[0]["trace_sha256"], evidence_digest=_digest("xml"),
        tool=receipt_tool(),
    )
    with pytest.raises(InvalidRequestError, match="本地容器回执"):
        parent.store.append_receipt(
            scope=scope, execution_id=record.execution_id, receipt=local,
            request_digest=_digest("req"), response_digest=_digest("res"), actor=ACTOR,
        )


# ------------------------------------------------------------------ 端到端


def test_full_chain_from_registration_to_collected_evidence(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    """把方案 §5.4 第 164–165 行串成一条链跑完，结论一律从库里读回。"""

    fx = Fixture.create(unified_mysql)
    scope = ResourceScope.project_scope(fx.scope.tenant, f"edx{uuid4().hex[:18]}")
    tenant = scope.tenant
    provider_id = f"eda-{uuid4().hex}"
    service, _, _, _ = harness(unified_mysql, tenant, scope=scope, provider_id=provider_id)
    record, created = service.register(
        scope=scope, tenant_id=tenant, provider_id=provider_id, spec=spec(),
        actor=ACTOR, now=_now(),
    )
    assert created is True
    probe = service.start_connection_test(
        scope=scope, tenant_id=tenant, provider_id=provider_id,
        provider_version_id=record.provider_version_id, actor=ACTOR, now=_now(),
    )
    assert probe.state is ProbeState.RUNNING
    settled = service.run_connection_test(scope=scope, probe_id=probe.probe_id, now=_now())
    assert settled.probe.state is ProbeState.PASSED
    approved = service.approve(
        scope=scope, provider_version_id=record.provider_version_id,
        probe_id=settled.probe.probe_id, actor="user:boss", now=_now(),
    )
    assert approved.status is ProviderStatus.ACTIVE
    assert STAGE in approved.granted_stages
    version, ctx, _bridge = service.execution_context(
        scope=scope, provider_version_id=record.provider_version_id, stage=STAGE, now=_now(),
    )
    assert ctx.provider_version_id == version.provider_version_id

    store = RemoteExecutionStore(unified_mysql.database)
    run_id = fx.submit(f"edx-{uuid4().hex[:16]}").run.run_id
    attempt = uuid4().hex
    key = f"edx-e2e-{attempt[:12]}"
    execution, fresh = store.begin(
        scope=scope, run_id=run_id, stage_id="simulation", attempt_id=attempt,
        provider_version_id=record.provider_version_id, identity=identity(key),
        input_digest=_digest("e2e-input"), attempt_identity=_digest(attempt),
        fencing_token=1, now=_now(),
    )
    assert fresh is True
    eid = execution.execution_id

    def leave(row: RemoteExecutionRecord,
              receipt: RemoteProviderReceipt) -> ExecutionReceiptRow:
        """在这条执行上追加一次留痕。"""

        return store.append_receipt(
            scope=scope, execution_id=row.execution_id, receipt=receipt,
            request_digest=_digest("req"), response_digest=_digest("res"), actor=ACTOR,
        )

    # 提交当时就留痕：这一步之后 Worker 挂了也能按同一幂等键回查。
    assert leave(execution, remote_receipt(execution, kind="submit", job=None)).seq == 1

    with_job = store.attach_job(scope=scope, execution_id=eid, remote_job_id=JOB,
                                fencing_token=1, now=_now())
    assert with_job.needs_reconcile is False
    store.advance(scope=scope, execution_id=eid, state=ExecutionState.RUNNING,
                  outcome=AdapterStatus.OK, fencing_token=1, now=_now())
    leave(execution, remote_receipt(execution, kind="query"))
    store.advance(scope=scope, execution_id=eid, state=ExecutionState.COLLECTING,
                  fencing_token=1, now=_now())
    collected = leave(execution, remote_receipt(execution, kind="collect",
                                               tool=receipt_tool(),
                                               evidence=_digest("results.xml"),
                                               evidence_ref=REPORT))
    assert collected.receipt.evidence_ref == REPORT
    done = store.advance(scope=scope, execution_id=eid, state=ExecutionState.SUCCEEDED,
                         outcome=AdapterStatus.OK, result_digest=_digest("files"),
                         fencing_token=1, now=_now())

    assert done.state is ExecutionState.SUCCEEDED and done.finished_at is not None
    assert done.result_digest == _digest("files")
    assert store.find_by_job(scope=scope, provider_version_id=record.provider_version_id,
                             remote_job_id=JOB).execution_id == eid
    kinds = [row.receipt.kind for row in reversed(store.list_receipts(scope=scope,
                                                                     execution_id=eid, limit=10))]
    assert kinds == ["submit", "query", "collect"]
    assert store.open_executions(scope=scope, now=_now() + timedelta(days=1)) == ()
    # 同一 attempt 再走一次提交：读回同一行，不会多出第 2 个作业。
    replay, again = store.begin(
        scope=scope, run_id=run_id, stage_id="simulation", attempt_id=attempt,
        provider_version_id=record.provider_version_id, identity=identity(key),
        input_digest=_digest("e2e-input"), attempt_identity=_digest(attempt),
        fencing_token=1, now=_now(),
    )
    assert again is False and replay.execution_id == eid
    assert count_rows(unified_mysql.database, "platform_remote_executions",
                      "attempt_id", attempt) == 1

