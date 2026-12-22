"""``GET /runs`` 的查询信封：过滤、签名游标与截断声明都在服务端判定。

只装真实鉴权链与异常映射，Run 存储一律用 fake；不接 MySQL、不执行 EDA，
因此这里断言的全是契约与边界，不含任何仿真结论（红线 1、9）。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v3.unified_runs import register_unified_run_routes
from app.models.design_snapshot import ToolchainProfile
from app.security.scope import ResourceScope
from app.workflow.unified.models import LaunchSpec, LogicalRun, RunState
from app.workflow.unified.profiles import DEFAULT_RESOURCES
from app.workflow.unified.runs import RunPage, RunQuery
from tests.support.ide_api import ACTOR, BASE, CURSOR_KEY, ide_client, workspace_scope

RUNS = f"{BASE}/runs"
RUN_ID = "1" * 32
DESIGN_ID = "2" * 32
NOW = datetime(2026, 12, 12, 8, 0, tzinfo=UTC)


def _run(run_id: str = RUN_ID, *, state: RunState = RunState.PASSED) -> LogicalRun:
    spec = LaunchSpec(
        runtime_profile="managed-simulation", runtime_profile_version=1,
        approved_toolchain=ToolchainProfile(), requested_resources=DEFAULT_RESOURCES,
        approved_resources=DEFAULT_RESOURCES,
    )
    return LogicalRun(
        run_id=run_id, scope=workspace_scope(ACTOR), design_id=DESIGN_ID,
        design_revision_id="3" * 32, snapshot_hash="sha256:" + "4" * 64,
        binding_checksum="sha256:" + "5" * 64, workflow_id="managed-simulation",
        workflow_version=1, workflow_sha256="sha256:" + "6" * 64, spec=spec,
        actor=ACTOR, state=state, generation=1, created_at=NOW,
    )


class _Runs:
    """记录每一次 ``page()`` 请求，用来断言过滤条件真的下沉到了存储层。"""

    def __init__(self, page: RunPage) -> None:
        self._page = page
        self.requests: list[RunQuery] = []
        self.scopes: list[ResourceScope] = []

    def page(self, *, scope: ResourceScope, request: RunQuery) -> RunPage:
        self.scopes.append(scope)
        self.requests.append(request)
        return self._page


@contextmanager
def _client(page: RunPage, *, cursor_key: bytes | None = CURSOR_KEY) -> Iterator[tuple[TestClient, _Runs]]:
    app = FastAPI()
    runs = _Runs(page)
    register_unified_run_routes(
        app, runs=cast(Any, runs), submissions=None, orchestrator=cast(Any, None),
        attempts=cast(Any, None), manifests=cast(Any, None), executions=cast(Any, None),
        cursor_key=cursor_key,
    )
    with ide_client(app, actor=ACTOR) as (client, _):
        yield client, runs


def test_run_listing_filters_and_pages_with_signed_cursor() -> None:
    page = RunPage(items=(_run(), _run("7" * 32, state=RunState.FAILED)), total=3,
                   next_created_at=NOW, next_run_id=RUN_ID)
    with _client(page) as (client, runs):
        first = client.get(RUNS, params={"limit": 2, "order": "newest", "states": ["PASSED", "FAILED"],
                                         "design_id": DESIGN_ID, "q": "fifo"})
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["total"] == 3 and body["count"] == 3 and body["has_more"] is True
        # total 是过滤命中的总量；本页没覆盖全部命中时 complete 必须是 false。
        assert body["complete"] is False
        assert body["filters"] == {"states": ["PASSED", "FAILED"], "design_id": DESIGN_ID,
                                   "workflow_id": None, "query": "fifo", "order": "newest", "limit": 2}
        assert [item["run_id"] for item in body["items"]] == [RUN_ID, "7" * 32]
        sent = runs.requests[0]
        assert sent.states == ("PASSED", "FAILED") and sent.design_id == DESIGN_ID
        assert sent.query == "fifo" and sent.oldest_first is False and sent.after_run_id is None
        assert runs.scopes == [workspace_scope(ACTOR)]

        second = client.get(RUNS, params={"limit": 2, "cursor": body["next_cursor"],
                                          "states": ["PASSED", "FAILED"], "design_id": DESIGN_ID, "q": "fifo"})
        assert second.status_code == 200, second.text
        resumed = runs.requests[1]
        assert resumed.after_run_id == RUN_ID and resumed.after_created_at == NOW
        # 游标是 (created_at, run_id) keyset，不是 offset：并发写入不会让人跳页。
        assert second.json()["complete"] is False


def test_run_cursor_is_bound_to_filters_and_rejects_tampering() -> None:
    page = RunPage(items=(_run(),), total=5, next_created_at=NOW, next_run_id=RUN_ID)
    with _client(page) as (client, runs):
        cursor = client.get(RUNS, params={"q": "fifo"}).json()["next_cursor"]
        runs.requests.clear()
        for params in ({"q": "other", "cursor": cursor}, {"cursor": cursor + "AAAA"},
                       {"cursor": "plain-text"}, {"cursor": cursor, "order": "oldest"},
                       {"cursor": cursor, "design_id": "9" * 32}):
            response = client.get(RUNS, params=params)
            assert response.status_code == 422, (params, response.text)
            assert response.json()["code"] == "INVALID_REQUEST", response.text
        assert not runs.requests, "游标与条件不匹配时不得落到存储层"


def test_run_listing_rejects_out_of_contract_parameters() -> None:
    with _client(RunPage(items=(), total=0)) as (client, runs):
        for params in ({"limit": 0}, {"limit": 101}, {"order": "random"},
                       {"states": ["NOT_A_STATE"]}, {"states": ["SUCCEEDED"]},
                       {"design_id": "zz"}, {"design_id": "A" * 32}, {"workflow_id": "not a name"},
                       {"q": "x" * 129}):
            response = client.get(RUNS, params=params)
            assert response.status_code == 422, (params, response.text)
            # 参数校验失败走 FastAPI 的 RequestValidationError，不伪造成业务 code。
            assert "detail" in response.json(), response.text
        assert not runs.requests


def test_run_listing_without_signing_key_serves_first_page_and_declares_truncation() -> None:
    # 与报告索引不同：Run 列表是历史 Run 的入口，缺游标密钥时不整体拒绝，
    # 而是照常过滤并给出精确总量，只用 complete=false 说明「还有看不到的」。
    page = RunPage(items=(_run(),), total=4)
    with _client(page, cursor_key=None) as (client, runs):
        response = client.get(RUNS, params={"design_id": DESIGN_ID})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["next_cursor"] is None and body["has_more"] is False
        assert body["complete"] is False and body["total"] == 4
        assert runs.requests[0].design_id == DESIGN_ID
        # 明文 cursor 可被伪造：没密钥时只能拒请求，不能自己拼一个能读的游标。
        forged = client.get(RUNS, params={"cursor": "anything"})
        assert forged.status_code == 500, forged.text
        assert forged.json()["code"] == "CONFIGURATION_ERROR"

    with _client(RunPage(items=(_run(),), total=1), cursor_key=None) as (client, _):
        done = client.get(RUNS)
        assert done.status_code == 200 and done.json()["complete"] is True


def test_run_listing_keeps_empty_page_terminal() -> None:
    # 就算存储层多给了一个游标坐标，空页也不得变成可继续翻的起点。
    with _client(RunPage(items=(), total=0, next_created_at=NOW, next_run_id=RUN_ID)) as (client, _):
        body = client.get(RUNS).json()
        assert body["items"] == [] and body["next_cursor"] is None and body["has_more"] is False
        # 命中 0 条且已经覆盖全部命中：complete 为 true，这不是被截断。
        assert body["complete"] is True


@pytest.mark.parametrize("order", ["newest", "oldest"])
def test_run_listing_maps_order_to_store_direction(order: str) -> None:
    with _client(RunPage(items=(), total=0)) as (client, runs):
        assert client.get(RUNS, params={"order": order}).status_code == 200
        assert runs.requests[0].oldest_first is (order == "oldest")
