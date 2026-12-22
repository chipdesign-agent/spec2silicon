"""工作区级持久通知流：``platform_run_events`` 的跨 Run 读取与只读路由。

这里断言的是「读的是同一批落库行、翻页不再靠前端拼接」：``total`` 只随过滤条件
变化、游标坐标必须成对、未登记种类不进 SQL、脱敏在读取侧仍然生效。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from app.api.v3.unified_notifications import register_notification_routes
from app.errors import InvalidRequestError
from app.events.store import (
    EVENT_KINDS,
    NOTIFICATION_KINDS,
    EventStore,
    FeedEntry,
    FeedPage,
    FeedQuery,
)
from app.persistence.platform_db import PlatformDatabase
from app.security.redaction import PATH_PLACEHOLDER
from app.security.scope import ResourceScope
from tests.support.ide_api import BASE, CURSOR_KEY, ide_client, workspace_scope

ACTOR = "user:ide"
NOTIFICATIONS = f"{BASE}/notifications"
RUN_ID = "1" * 32
NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)


def _row(event_id: int, *, kind: str = "patch_proposed", run_id: str = RUN_ID,
         payload: dict[str, object] | None = None, moment: datetime | None = None) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "run_id": run_id,
        "seq": event_id,
        "kind": kind,
        "job_id": None,
        "payload_json": json.dumps(payload if payload is not None else {"note": f"n{event_id}"}),
        "created_at": moment or (NOW + timedelta(seconds=event_id)).replace(tzinfo=None),
    }


def _rows(count: int, **kwargs: Any) -> list[dict[str, Any]]:
    """造 ``count`` 行：主键越大时间越晚，与 ORDER BY created_at DESC 的返回序一致。"""

    return [_row(1000 - index, **kwargs) for index in range(count)]


def _feed_store(rows: list[dict[str, Any]], total: int) -> tuple[EventStore, list[tuple[str, tuple[object, ...]]]]:
    db = Mock(spec=PlatformDatabase)
    # PlatformDatabase.connection() 是按上下文管理器用的，spec Mock 不会自带 __enter__。
    db.connection.return_value = MagicMock()
    statements: list[tuple[str, tuple[object, ...]]] = []
    db.fetch_all.side_effect = lambda _conn, sql, params: (statements.append((sql, tuple(params))) or rows)
    db.fetch_one.side_effect = lambda _conn, sql, params: (statements.append((sql, tuple(params))) or {"total": total})
    return EventStore(db), statements


def _scope() -> ResourceScope:
    return workspace_scope(ACTOR)


def test_notification_kinds_are_registered_and_have_writers() -> None:
    """默认清单必须是已登记种类的子集，且不含没有任何写入方的空位。"""

    assert NOTIFICATION_KINDS < EVENT_KINDS
    assert "run_manifest_published" in NOTIFICATION_KINDS and "patch_decided" in NOTIFICATION_KINDS
    # 机器粒度的执行噪声与「无写入方」的登记种类都不该出现在默认通知里。
    for kind in ("job_running", "job_finished", "stage_published", "resource_sample",
                 "tool_blocked", "tool_fallback", "session_revoked"):
        assert kind not in NOTIFICATION_KINDS, kind


def test_feed_scopes_by_workspace_and_orders_by_time_then_event_id() -> None:
    store, statements = _feed_store(_rows(2), total=2)
    page = store.feed(scope=_scope(), request=FeedQuery(limit=10))
    assert [entry.event_id for entry in page.items] == [1000, 999]
    assert page.total == 2 and page.next_event_id is None and page.next_created_at is None
    select, count = statements
    assert "FROM platform_run_events" in select[0]
    assert "ORDER BY created_at DESC, event_id DESC" in select[0]
    assert "scope_key=%s" in count[0] and "created_at<" not in count[0]
    # 默认种类集合化，翻页不会因为 dict 顺序而改变 SQL。
    assert count[1][0] == _scope().scope_key
    assert count[1][1:] == tuple(sorted(NOTIFICATION_KINDS))


def test_feed_keyset_cursor_extends_the_same_filter_and_probes_one_row() -> None:
    rows = _rows(4)
    store, statements = _feed_store(rows, total=41)
    page = store.feed(scope=_scope(), request=FeedQuery(
        kinds=("patch_proposed", "run_manifest_published"), run_id=RUN_ID, limit=3,
        after_created_at=NOW, after_event_id=1005,
    ))
    assert page.total == 41 and len(page.items) == 3
    # limit+1 探测行决定还有没有下一页；游标坐标取本页最后一行。
    assert page.next_event_id == 998 and page.next_created_at is not None
    select, count = statements
    assert "(created_at<%s OR (created_at=%s AND event_id<%s))" in select[0]
    assert select[1][-1] == 4
    assert count[1] == select[1][: len(count[1])]
    assert "kind IN (%s,%s)" in select[0] and "run_id=%s" in select[0]
    assert select[1].count("patch_proposed") == 1 and select[1].count(RUN_ID) == 1
    assert select[1][1:3] == ("patch_proposed", "run_manifest_published")


def test_feed_rejects_unregistered_kinds_and_partial_cursors_before_sql() -> None:
    store, statements = _feed_store([], total=0)
    db_scope = _scope()
    with pytest.raises(InvalidRequestError, match="未登记"):
        store.feed(scope=db_scope, request=FeedQuery(kinds=("NOT_A_KIND",)))
    with pytest.raises(InvalidRequestError, match="游标"):
        store.feed(scope=db_scope, request=FeedQuery(after_event_id=7))
    with pytest.raises(InvalidRequestError, match="游标"):
        store.feed(scope=db_scope, request=FeedQuery(after_created_at=NOW))
    for limit in (0, 101):
        with pytest.raises(ValidationError):
            FeedQuery(limit=limit)
    with pytest.raises(InvalidRequestError):
        store.feed(scope=ResourceScope.project_scope("acme", "chip"), request=FeedQuery())
    assert not statements, "参数不合法时不得落到存储层"


def test_feed_redacts_locations_on_read_without_touching_other_fields() -> None:
    row = _row(2001, payload={"reason": "/home/aw/cda-orfs-work/build/fifo.log", "attempt_id": RUN_ID})
    store, _ = _feed_store([row], total=1)
    entry = store.feed(scope=_scope(), request=FeedQuery(kinds=("patch_proposed",))).items[0]
    # 宿主路径必须被替掉，但证据身份（attempt 主键）不能被当成位置一起抹掉。
    assert entry.payload["reason"] == PATH_PLACEHOLDER
    assert entry.payload["attempt_id"] == RUN_ID
    assert entry.event_id == 2001 and entry.created_at.tzinfo is not None


def test_feed_requires_workspace_scope_and_typed_rows() -> None:
    store, _ = _feed_store([], total=0)
    assert FeedPage(items=(), total=0).next_event_id is None
    with pytest.raises(InvalidRequestError):
        store.feed(scope=ResourceScope.tenant_scope("acme"), request=FeedQuery())
    with pytest.raises(ValueError, match="extra_fields|Extra inputs"):
        FeedEntry(event_id=1, run_id=RUN_ID, seq=1, kind="patch_proposed",
                  created_at=NOW, unexpected=1)  # type: ignore[call-arg]


class _Events:
    """替身 EventStore：记录每次 feed 请求，断言过滤条件真的下沉到存储层。"""

    def __init__(self, *pages: FeedPage) -> None:
        self._pages = list(pages)
        self.requests: list[FeedQuery] = []
        self.scopes: list[ResourceScope] = []

    def feed(self, *, scope: ResourceScope, request: FeedQuery) -> FeedPage:
        self.scopes.append(scope)
        self.requests.append(request)
        return self._pages[min(len(self.requests) - 1, len(self._pages) - 1)]


def _entry(event_id: int, **updates: Any) -> FeedEntry:
    values: dict[str, Any] = {
        "event_id": event_id, "run_id": RUN_ID, "seq": event_id, "kind": "patch_proposed",
        "job_id": None, "payload": {"note": f"n{event_id}"}, "created_at": NOW,
    }
    values.update(updates)
    return FeedEntry.model_validate(values)


def _page(count: int, total: int, *, next_id: int | None = None) -> FeedPage:
    return FeedPage(
        items=tuple(_entry(1000 + index) for index in range(count)), total=total,
        next_created_at=None if next_id is None else NOW, next_event_id=next_id,
    )


@contextmanager
def _client(page: FeedPage, *, cursor_key: bytes | None = CURSOR_KEY) -> Iterator[tuple]:
    app = FastAPI()
    events = _Events(page)
    register_notification_routes(app, events=cast(Any, events), cursor_key=cursor_key)
    with ide_client(app, actor=ACTOR) as (client, directory):
        yield client, events, directory


def test_notifications_page_echoes_filters_and_pages_with_signed_cursor() -> None:
    with _client(_page(2, 7, next_id=1001)) as (client, events, directory):
        first = client.get(NOTIFICATIONS, params={"limit": 2, "kinds": ["patch_decided", "patch_proposed"]})
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["total"] == 7 and body["count"] == 7 and body["has_more"] is True
        assert body["complete"] is False
        assert body["filters"] == {"kinds": ["patch_decided", "patch_proposed"], "run_id": None, "limit": 2}
        assert body["available_kinds"] == sorted(NOTIFICATION_KINDS)
        assert body["retention_days"] == 7
        assert [item["event_id"] for item in body["items"]] == [1000, 1001]
        assert body["items"][0]["payload"] == {"note": "n1000"}
        assert events.requests[0].kinds == ("patch_decided", "patch_proposed")
        assert events.requests[0].after_event_id is None
        second = client.get(NOTIFICATIONS, params={"limit": 2, "cursor": body["next_cursor"],
                                                   "kinds": ["patch_decided", "patch_proposed"]})
        assert second.status_code == 200, second.text
        resumed = events.requests[1]
        assert resumed.after_event_id == 1001 and resumed.after_created_at == NOW
        # 每一页都在鉴权后的工作区作用域里查库；只读流不写审计，不制造噪声。
        assert events.scopes == [workspace_scope(ACTOR)] * 2
        assert not directory.events


def test_notifications_cursor_is_bound_to_filters_and_rejects_tampering() -> None:
    with _client(_page(1, 5, next_id=1000)) as (client, events, _):
        cursor = client.get(NOTIFICATIONS, params={"run_id": RUN_ID}).json()["next_cursor"]
        events.requests.clear()
        for params in ({"run_id": "2" * 32, "cursor": cursor}, {"cursor": cursor + "AAA"},
                       {"cursor": "plain-text"}, {"cursor": cursor, "limit": 20},
                       {"cursor": cursor, "kinds": ["job_running"]}):
            response = client.get(NOTIFICATIONS, params=params)
            assert response.status_code == 422, (params, response.text)
            assert response.json()["code"] == "INVALID_REQUEST", response.text
        assert not events.requests, "游标不匹配时不得落到存储层"


def test_notifications_reject_out_of_contract_parameters() -> None:
    with _client(_page(0, 0)) as (client, events, _):
        events.requests.clear()
        for params in ({"limit": 0}, {"limit": 101}, {"kinds": ["NOT_A_KIND"]},
                       {"kinds": ["job_running"] * 13}, {"run_id": "x" * 129}, {"run_id": ""}):
            response = client.get(NOTIFICATIONS, params=params)
            # 参数校验失败走 FastAPI 的 RequestValidationError，不伪造成业务 code。
            assert response.status_code == 422, (params, response.text)
            assert "detail" in response.json(), response.text
        assert not events.requests
        # 机器粒度种类允许显式查询，但不属于默认清单。
        assert client.get(NOTIFICATIONS, params={"kinds": ["job_running"]}).status_code == 200
        assert events.requests[-1].kinds == ("job_running",)


def test_notifications_without_signing_key_serve_first_page_only() -> None:
    with _client(_page(2, 9), cursor_key=None) as (client, events, _):
        body = client.get(NOTIFICATIONS).json()
        assert body["has_more"] is False and body["next_cursor"] is None
        assert body["complete"] is False and body["total"] == 9
        assert events.requests[0].after_event_id is None
        forged = client.get(NOTIFICATIONS, params={"cursor": "bWVvZS5kZWFkYmVlZg.deadbeef"})
        assert forged.status_code == 500
        assert forged.json()["code"] == "CONFIGURATION_ERROR"


def test_notifications_empty_page_is_terminal_and_complete() -> None:
    with _client(_page(0, 0)) as (client, events, _):
        body = client.get(NOTIFICATIONS, params={"run_id": "9" * 32}).json()
        assert body["items"] == [] and body["total"] == 0 and body["count"] == 0
        assert body["next_cursor"] is None and body["has_more"] is False
        # 0 命中且已覆盖全部命中行 = 到底，不是被截断。
        assert body["complete"] is True
        assert events.requests[0].run_id == "9" * 32


def test_notifications_ignore_store_cursor_coordinates_on_empty_page() -> None:
    # 存储层多给了一组游标坐标也不得把「空页 + 游标」送进响应模型。
    with _client(FeedPage(items=(), total=0, next_created_at=NOW, next_event_id=1000)) as (client, _, _):
        body = client.get(NOTIFICATIONS).json()
        assert body["next_cursor"] is None and body["has_more"] is False
        assert body["complete"] is True
