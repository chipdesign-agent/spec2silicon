"""EDA Provider IDE 路由：四个事实分栏、探测先受理后轮询、能力只能来自批准。

存储层的唯一键/CAS 在 ``tests/integration/test_eda_providers_mysql.py`` 里盯；
这里只盯控制器不许越过的线（方案 §5.4）：

* 写入口要求 ``PROJECT_ADMIN``，鉴权按工作区判、数据落在项目作用域；
* 登记成功只回显配置：能力恒为空、``status=pending``，客户端手填能力一律 422；
* ``POST .../connection-tests`` 用 ``Idempotency-Key`` 换 202 + probe ID，
  真实网络在后台跑，重放读回**当前**探测而不是当初那份 running 快照；
* 队列满时在写 running 行**之前**就 429，不留没人认领的探测；
* 批准只接受已终结的探测；``status`` 请求体里没有 ``active`` 这个选项；
* 任何响应体的 ``facts.simulation_passed`` 都是 ``false``——探测不产生仿真证据。

领域规则（端点对账、降级、摘要校验）在 ``test_provider_service.py`` 已覆盖，
这里的假件直接复用，避免同一套编排规则在两处各写一遍、各处漂移一次。
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v3.ide_providers import BoundedProbeDispatcher, register_ide_provider_routes
from app.errors import ProbeBackpressureError
from app.security.authorization import Action
from app.security.scope import Role
from app.tools.eda.remote_adapter import AdapterStatus, DiscoverResult
from app.verification.provider_models import (
    ProbeFailure,
    ProbeFindings,
    ProviderProbeRecord,
    ProviderVersionRecord,
    RemoteProviderSpec,
)
from tests.support.ide_api import BASE, ide_client
from tests.unit.test_ide_profiles_api_v3 import FakeOperations
from tests.unit.test_provider_service import (
    ENDPOINT_ID,
    PROVIDER_ID,
    FakeProviderStore,
    StubAdapter,
    findings,
    make_spec,
    service,
)

PROVIDERS = f"{BASE}/eda-providers"
PROVIDER = f"{PROVIDERS}/{PROVIDER_ID}"
VERSIONS = f"{PROVIDER}/versions"
CONNECTION_TESTS = f"{PROVIDER}/connection-tests"
APPROVALS = f"{PROVIDER}/approvals"
STATUS = f"{PROVIDER}/status"
ETAG = re.compile(r'^"ide-v1-[0-9a-f]{64}"$')
HEX32 = re.compile(r"^[0-9a-f]{32}$")


# --------------------------------------------------------------------- 夹具


class ApiProviderStore(FakeProviderStore):
    """把假件的自增主键整形成 ``EntityId``（32 位十六进制）。

    域层单测关心编排规则，id 形状无所谓；但 IDE 契约对主键有正则要求，
    路由响应过 DTO 时 ``pv-eda-acme-1`` 会被直接拒掉——所以只在 API 侧整形。
    """

    def register_version(
        self, *, scope: Any, tenant_id: str, provider_id: str,
        spec: RemoteProviderSpec, actor: str, now: datetime,
    ) -> tuple[ProviderVersionRecord, bool]:
        before = set(self.versions)
        record, created = super().register_version(
            scope=scope, tenant_id=tenant_id, provider_id=provider_id,
            spec=spec, actor=actor, now=now,
        )
        if not created:
            return record, False
        alias = uuid4().hex
        stale = next(iter(self.versions.keys() - before))
        self.versions[alias] = replace(self.versions.pop(stale), provider_version_id=alias)
        return self.versions[alias], True

    def start_probe(
        self, *, scope: Any, tenant_id: str, provider_id: str,
        provider_version_id: str, actor: str, now: datetime,
    ) -> ProviderProbeRecord:
        before = set(self.probes)
        super().start_probe(
            scope=scope, tenant_id=tenant_id, provider_id=provider_id,
            provider_version_id=provider_version_id, actor=actor, now=now,
        )
        alias = uuid4().hex
        stale = next(iter(self.probes.keys() - before))
        self.probes[alias] = replace(self.probes.pop(stale), probe_id=alias)
        return self.probes[alias]


class Queued:
    """后台派发的手动队列：202 之后由测试决定何时真正去探测。"""

    def __init__(self) -> None:
        self.tasks: list[Callable[[], None]] = []

    def __call__(self, task: Callable[[], None]) -> None:
        self.tasks.append(task)

    def drain(self) -> int:
        ran = len(self.tasks)
        while self.tasks:
            self.tasks.pop(0)()
        return ran


class GateDispatcher(BoundedProbeDispatcher):
    """只控制 202 之前的队列预检；单测不需要真实线程池转起来。"""

    def __init__(self, *, blocked: bool = False) -> None:
        super().__init__(workers=1, pending=1)
        self.blocked = blocked

    def full(self) -> bool:
        return self.blocked


def spec_body(**spec_over: object) -> dict[str, Any]:
    """正文由域模型自己序列化，避免测试与契约各维护一份键清单。"""
    return {
        "schema": 1,
        "provider_id": PROVIDER_ID,
        "spec": make_spec(**spec_over).model_dump(mode="json", by_alias=True),
    }


def bridge_discovery() -> DiscoverResult:
    """桥给出的正常 discovery 结果：四层全通 + 一个 simulation 工具。"""

    return DiscoverResult(status=AdapterStatus.OK, findings=findings())


def missing_local(vendor: str) -> ProbeFindings:
    """降级路径的结论：没装就是没装，四层全假。"""
    return ProbeFindings(
        reachable=False, protocol_ok=False, auth_ok=False,
        failure=ProbeFailure.NOT_INSTALLED, detail=f"{vendor} 未安装", transport="local",
    )


@dataclass
class Harness:
    app: FastAPI
    store: ApiProviderStore
    queued: Queued
    operations: FakeOperations
    adapter: StubAdapter | None
    gate: BoundedProbeDispatcher

    def head(self, client: TestClient, **spec_over: object) -> dict[str, Any]:
        """登记并返回详情；多数用例都要先有一个 provider。"""
        resp = client.post(PROVIDERS, json=spec_body(**spec_over))
        assert resp.status_code == 201, resp.text
        return resp.json()

    def started(self, client: TestClient, version_id: str, key: str = "k1") -> dict[str, Any]:
        resp = client.post(
            CONNECTION_TESTS, params={"provider_version_id": version_id},
            headers={"Idempotency-Key": key},
        )
        assert resp.status_code == 202, resp.text
        return resp.json()


def build(
    *, store: ApiProviderStore | None = None, adapter: StubAdapter | None = None,
    gate: BoundedProbeDispatcher | None = None, **service_kw: Any,
) -> Harness:
    app = FastAPI()
    provider_store = store or ApiProviderStore()
    queued = Queued()
    operations = FakeOperations()
    dispatcher = gate or GateDispatcher()
    register_ide_provider_routes(
        app,
        providers=service(store=provider_store, adapter=adapter, dispatcher=queued,
                          **service_kw),
        operations=operations, dispatcher=dispatcher,
    )
    return Harness(app=app, store=provider_store, queued=queued, operations=operations,
                   adapter=adapter, gate=dispatcher)


# ------------------------------------------------------------------ 读取边界


def test_empty_list_is_honest_and_leaves_plain_read_unaudited() -> None:
    harness = build()
    with ide_client(harness.app) as (client, directory):
        got = client.get(PROVIDERS)
        assert got.status_code == 200, got.text
        assert got.json() == {"items": [], "truncated": False}
        # READ 不在 AUDITED_ACTIONS 里：provider 列表只是配置视图，没有产生任何证据。
        assert directory.actions() == []


def test_list_shows_only_the_head_version_of_each_provider() -> None:
    harness = build()
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        head = harness.head(client)
        harness.head(client, notes="第二版配置")
        body = client.get(PROVIDERS).json()
        assert len(body["items"]) == 1, "同一 provider 不在列表里摊成多行"
        assert body["items"][0]["version"] == head["version"] + 1
        assert body["items"][0]["granted_stages"] == []
        # 配置历史仍然存在，只是不进列表。
        assert len(client.get(VERSIONS).json()["items"]) == 2


def test_unknown_provider_detail_and_versions_are_both_404() -> None:
    harness = build()
    with ide_client(harness.app) as (client, _):
        assert client.get(PROVIDER).status_code == 404
        assert client.get(VERSIONS).status_code == 404


def test_other_accept_negotiation_is_refused_not_silently_downgraded() -> None:
    """没有旧契约同路径实现时，非 IDE Accept 必须是 406，不能给一份旧形状。"""
    harness = build()
    with ide_client(harness.app) as (client, _):
        got = client.get(PROVIDERS, headers={"Accept": "application/json"})
        assert got.status_code == 406, got.text
        assert got.json()["code"] == "NOT_ACCEPTABLE"


# ------------------------------------------------------------------ 鉴权分档


def test_developer_can_read_but_not_register() -> None:
    harness = build()
    with ide_client(harness.app, role=Role.DEVELOPER) as (client, directory):
        assert client.get(PROVIDERS).status_code == 200
        blocked = client.post(PROVIDERS, json=spec_body())
        assert blocked.status_code == 403, blocked.text
        assert blocked.json()["code"] == "ACCESS_DENIED"
    assert Action.MANAGE_REGISTRY in directory.actions()
    assert harness.store.versions == {}, "被拒的写请求不许碰到存储"


def test_viewer_cannot_even_start_a_connection_test() -> None:
    harness = build()
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
    with ide_client(harness.app, role=Role.VIEWER) as (client, _):
        got = client.post(CONNECTION_TESTS, params={"provider_version_id": version_id},
                          headers={"Idempotency-Key": "k1"})
        assert got.status_code == 403, got.text
    assert harness.store.probes == {}, "鉴权失败不能留下 running 行"


# -------------------------------------------------------------- 登记：只是配置


def test_register_returns_pending_with_empty_capabilities() -> None:
    harness = build()
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        body = harness.head(client)
        assert body["status"] == "pending"
        assert body["granted_stages"] == [] and body["tools"] == []
        assert body["source_probe_id"] is None and body["capability_digest"] is None
        assert body["connection"] is None and body["probe_count"] == 0
        assert body["spec"]["endpoint_id"] == ENDPOINT_ID
        # 四个事实里只有"登记成功"成立——这一条是红线 1/9 在 API 层的落点。
        assert body["facts"] == {
            "registered": True, "probe_passed": False,
            "license_available": False, "simulation_passed": False,
        }
        assert HEX32.match(body["provider_version_id"])


def test_register_echoes_etag_and_reuses_identical_config() -> None:
    harness = build()
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        first = client.post(PROVIDERS, json=spec_body())
        assert ETAG.match(first.headers["etag"]), first.headers
        again = client.post(PROVIDERS, json=spec_body())
        assert again.status_code == 200, "同样的配置不该再长出一个版本"
        assert again.json()["provider_version_id"] == first.json()["provider_version_id"]
        assert len(harness.store.versions) == 1


def test_register_refuses_client_supplied_capabilities() -> None:
    """能力只能来自 discovery + 批准：请求体里塞不进任何能力字段。"""
    harness = build()
    payload = spec_body()
    payload["spec"]["granted_stages"] = ["simulation"]
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        got = client.post(PROVIDERS, json=payload)
        assert got.status_code == 422, got.text
    assert harness.store.versions == {}


def test_register_rejects_unknown_vendor_before_touching_store() -> None:
    """候选品牌只能从服务端目录里挑，客户端改一个字就不落库。"""
    harness = build()
    payload = spec_body()
    payload["spec"]["vendor"] = "synopsys"
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        got = client.post(PROVIDERS, json=payload)
        assert got.status_code == 422, got.text
    assert harness.store.versions == {}


def test_register_requires_an_approved_endpoint_in_this_scope() -> None:
    harness = build(endpoints=None)
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        got = client.post(PROVIDERS, json=spec_body())
        assert got.status_code == 422, got.text
        assert got.json()["code"] == "INVALID_REQUEST"
    assert harness.store.versions == {}


def test_register_requires_enabled_registry_entry() -> None:
    harness = build(entry=None)
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        got = client.post(PROVIDERS, json=spec_body())
        assert got.status_code == 409, got.text
        assert got.json()["code"] == "CONFLICT"


# ---------------------------------------------------------- 连接探测：受理与轮询


def test_connection_test_is_accepted_then_resolves_in_background() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        accepted = harness.started(client, version_id)
        assert accepted["state"] == "running" and accepted["findings"] is None
        assert accepted["finished_at"] is None

        polling = client.get(f"{CONNECTION_TESTS}/{accepted['probe_id']}")
        assert polling.status_code == 200 and polling.headers["Retry-After"] == "1"
        assert polling.json()["state"] == "running"
        assert client.get(CONNECTION_TESTS).status_code == 200

        assert harness.queued.drain() == 1
        done = client.get(f"{CONNECTION_TESTS}/{accepted['probe_id']}").json()
        assert done["state"] == "passed"
        assert done["findings"]["transport"] == "http"
        assert done["findings"]["ran_simulation"] is False
        assert done["capability_digest"].startswith("sha256:")
        assert "Retry-After" not in client.get(
            f"{CONNECTION_TESTS}/{accepted['probe_id']}"
        ).headers


def test_connection_test_replays_without_second_roundtrip() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        first = harness.started(client, version_id, key="same")
        replay = client.post(CONNECTION_TESTS, params={"provider_version_id": version_id},
                             headers={"Idempotency-Key": "same"})
        assert replay.status_code == 200, replay.text
        assert replay.json()["probe_id"] == first["probe_id"]
        assert len(harness.store.probes) == 1, "同键重试不能变成两次真实探测"

        # 跑完之后再重放：读回的是当前结论，不是当初那份 running 快照。
        harness.queued.drain()
        after = client.post(CONNECTION_TESTS, params={"provider_version_id": version_id},
                            headers={"Idempotency-Key": "same"})
        assert after.status_code == 200 and after.json()["state"] == "passed"


def test_connection_test_key_is_bound_to_the_target_version() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        first = harness.head(client)["provider_version_id"]
        second = harness.head(client, notes="换了配置")["provider_version_id"]
        harness.started(client, first, key="k")
        got = client.post(CONNECTION_TESTS, params={"provider_version_id": second},
                          headers={"Idempotency-Key": "k"})
        assert got.status_code == 409, got.text


def test_connection_test_requires_idempotency_key() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        got = client.post(CONNECTION_TESTS, params={"provider_version_id": version_id})
        assert got.status_code == 422, got.text
    assert harness.store.probes == {}


def test_connection_test_version_of_another_provider_is_404() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        got = client.get(f"{BASE}/eda-providers/other-eda/connection-tests",
                         params={"provider_version_id": version_id},
                         headers={"Idempotency-Key": "k"})
        assert got.status_code == 404, got.text
        assert client.get(f"{CONNECTION_TESTS}/{version_id}").status_code == 404
    assert harness.store.probes == {}


def test_connection_test_refuses_queue_backpressure_before_writing() -> None:
    harness = build(gate=GateDispatcher(blocked=True))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        got = client.post(CONNECTION_TESTS, params={"provider_version_id": version_id},
                          headers={"Idempotency-Key": "k"})
        assert got.status_code == 429, got.text
        assert got.json()["code"] == "PROBE_BACKPRESSURE"
    assert harness.store.probes == {}, "队列满时不能留下没人跑的 running 行"


def test_probe_history_is_newest_first_and_truncated_honestly() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        harness.started(client, version_id, key="k1")
        harness.queued.drain()
        second = harness.started(client, version_id, key="k2")["probe_id"]
        page = client.get(CONNECTION_TESTS, params={"provider_version_id": version_id}).json()
        assert page["items"][0]["probe_id"] == second, "后来的探测排在前面"
        assert [item["state"] for item in page["items"]] == ["running", "passed"]
        assert page["truncated"] is False


def test_degraded_probe_reports_not_installed_without_faking_pass() -> None:
    """没有桥时做宿主检查；结论仍然分层落进同一套 DTO，不多给一个事实。"""
    harness = build(local_probe=missing_local)
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        probe = harness.started(client, version_id)
        harness.queued.drain()
        done = client.get(f"{CONNECTION_TESTS}/{probe['probe_id']}").json()
        assert done["state"] == "failed"
        assert done["findings"]["failure"] == "not_installed"
        assert done["findings"]["tools"] == []
        detail = client.get(PROVIDER).json()
        assert detail["facts"] == {
            "registered": True, "probe_passed": False,
            "license_available": False, "simulation_passed": False,
        }
        assert detail["granted_stages"] == []


# ------------------------------------------------------------ 批准与启停


def test_approval_needs_a_finished_probe() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        probe = harness.started(client, version_id)
        got = client.post(APPROVALS, json={"schema": 1, "provider_version_id": version_id,
                                           "probe_id": probe["probe_id"]})
        assert got.status_code == 409, got.text
        assert got.json()["code"] == "CONFLICT"


def test_approval_grants_only_what_discovery_found() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        probe = harness.started(client, version_id)
        harness.queued.drain()
        approved = client.post(APPROVALS, json={"schema": 1, "provider_version_id": version_id,
                                                "probe_id": probe["probe_id"]})
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["status"] == "active"
        assert body["granted_stages"] == ["simulation"]
        assert body["tools"][0]["license"] == "available"
        assert "signoff" not in body["tools"][0], "已批准能力回显的是身份摘要"
        assert body["source_probe_id"] == probe["probe_id"]
        assert body["approved_adapters"] == [["cocotb", "results-xml"]]
        assert body["facts"]["probe_passed"] is True
        # 探测通过也不等于仿真通过：这一条恒为 false，与批准无关。
        assert body["facts"]["simulation_passed"] is False
        assert ETAG.match(approved.headers["etag"])
        assert client.get(PROVIDERS).json()["items"][0]["granted_stages"] == ["simulation"]


def test_approval_rejects_probe_from_another_version() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        other = harness.head(client, notes="换了配置")["provider_version_id"]
        probe = harness.started(client, version_id)
        harness.queued.drain()
        got = client.post(APPROVALS, json={"schema": 1, "provider_version_id": other,
                                           "probe_id": probe["probe_id"]})
        assert got.status_code == 404, got.text


def test_status_endpoint_cannot_set_active() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        got = client.post(STATUS, json={"schema": 1, "provider_version_id": version_id,
                                        "status": "active"})
        assert got.status_code == 422, got.text
    assert harness.store.versions[version_id].status.value == "pending"


def test_status_transitions_follow_the_state_machine() -> None:
    harness = build(adapter=StubAdapter(bridge_discovery()))
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        disabled = client.post(STATUS, json={"schema": 1, "provider_version_id": version_id,
                                             "status": "disabled", "expected_status": "pending"})
        assert disabled.status_code == 200, disabled.text
        assert disabled.json()["status"] == "disabled"
        assert client.post(APPROVALS, json={"schema": 1,
                                            "provider_version_id": version_id,
                                            "probe_id": "a" * 32}).status_code == 404
        # 停用之后探测被拒，状态机也不给"重新启用"的近路。
        assert client.post(CONNECTION_TESTS, params={"provider_version_id": version_id},
                           headers={"Idempotency-Key": "k"}).status_code == 409
        assert client.post(STATUS, json={"schema": 1, "provider_version_id": version_id,
                                          "status": "blocked"}).status_code == 409


def test_status_cas_conflict_is_reported_not_silently_applied() -> None:
    harness = build()
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        got = client.post(STATUS, json={"schema": 1, "provider_version_id": version_id,
                                        "status": "archived", "expected_status": "active"})
        assert got.status_code == 409, got.text
        assert harness.store.versions[version_id].status.value == "pending"


def test_detail_version_of_another_provider_is_not_reachable() -> None:
    harness = build()
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        hijacked = client.get(f"{BASE}/eda-providers/other-eda",
                              params={"provider_version_id": version_id})
        assert hijacked.status_code == 404, hijacked.text


# ------------------------------------------------------- 有界派发器自身语义


def test_probe_dispatcher_caps_inflight_work() -> None:
    gate = threading.Event()
    pool = BoundedProbeDispatcher(workers=1, pending=1)
    assert pool.limit == 2
    try:
        pool.submit(lambda: gate.wait(5))
        pool.submit(lambda: gate.wait(5))
        assert pool.full()
        with pytest.raises(ProbeBackpressureError):
            pool.submit(lambda: None)
    finally:
        gate.set()
        pool.shutdown()
    # 收口后名额恒满：没有线程会来跑，就不该再有人认领探测。
    assert pool.stopped and pool.full()


def test_probe_dispatcher_rejects_unbounded_configuration() -> None:
    for workers, pending in ((0, 4), (2, 0)):
        with pytest.raises(ValueError):
            BoundedProbeDispatcher(workers=workers, pending=pending)


def test_app_shutdown_stops_accepting_new_probes() -> None:
    """lifespan 必须真的接上探测池：收口后不再写没人跑的 running 行。"""

    pool = BoundedProbeDispatcher(workers=1, pending=1)
    harness = build(adapter=StubAdapter(bridge_discovery()), gate=pool)
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        version_id = harness.head(client)["provider_version_id"]
        assert harness.started(client, version_id)["state"] == "running"
    assert pool.stopped
    with ide_client(harness.app, role=Role.PROJECT_ADMIN) as (client, _):
        got = client.post(CONNECTION_TESTS, params={"provider_version_id": version_id},
                          headers={"Idempotency-Key": "after-shutdown"})
        assert got.status_code == 429, got.text
        assert got.json()["code"] == "PROBE_BACKPRESSURE"
    assert len(harness.store.probes) == 1, "收口后的请求不能又挂一条新的进行中"
