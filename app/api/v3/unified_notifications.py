"""工作区级持久通知 API：跨 Run 的已落库活动，前端不再靠 SSE 与事件页拼接。

边界（与 :mod:`app.events.store` 一致）：

* **没有第二份通知账**。这一页读的是与状态变更同事务写入的
  ``platform_run_events`` 行；本模块只做鉴权、参数收窄与游标签名，
  不把事件翻译成结论，也不生成任何工具没给出的东西（红线 1、8、9）。
* 事件表按 ``EVENT_RETENTION_DAYS`` 保留，超期由运维 :meth:`EventStore.prune` 清理。
  因此响应必须带上保留天数，前端必须说明这不是完整历史归档。
* ``payload`` 是脱敏后的事件正文原样投影，前端不解释其业务含义。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from pydantic import Field, StringConstraints

from app.api.v3.config import IDE_CURSOR_KEY_ENV
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id
from app.api.v3.designs import _workspace_scope
from app.api.v3.ide_contract import CursorBinding, CursorCodec, CursorPosition, Page
from app.api.v3.unified_runs import WORKSPACE
from app.errors import ConfigurationError
from app.events.store import (
    EVENT_KINDS,
    EVENT_RETENTION_DAYS,
    MAX_FEED_LIMIT,
    NOTIFICATION_KINDS,
    EventStore,
    FeedEntry,
    FeedQuery,
)
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.workflow.unified.models import Contract

NOTIFICATIONS = f"{WORKSPACE}/notifications"

#: 事件主键是全局自增，作为 keyset 的第二坐标；游标里只放十进制字符串。
_EVENT_ID = Annotated[int, Field(ge=1)]
#: 事件 run_id 兼容企业 32 位十六进制与历史 v2 形态，因此只按长度与字符集收窄。
_RUN_ID = Annotated[str | None, Query(min_length=1, max_length=128)]
#: 允许过滤到 ``EVENT_KINDS`` 全集（默认只取通知级种类），但不接受自由字符串。
_EVENT_KIND = Annotated[str, StringConstraints(pattern=f"^({'|'.join(sorted(EVENT_KINDS))})$")]


class NotificationView(Contract):
    """一条持久通知：事件行的投影，不附加任何推断出的状态或结论。"""

    event_id: _EVENT_ID
    run_id: str = Field(max_length=128)
    seq: int = Field(ge=1)
    kind: str = Field(min_length=1, max_length=48)
    job_id: str | None = Field(default=None, max_length=64)
    created_at: datetime
    payload: dict[str, object] = Field(default_factory=dict)


class NotificationQueryView(Contract):
    """回显本次翻页绑定的条件；条件变了旧游标即失效。"""

    kinds: tuple[str, ...]
    run_id: str | None
    limit: int = Field(ge=1, le=MAX_FEED_LIMIT)


class NotificationPageView(Page[NotificationView]):
    total: int = Field(ge=0)
    filters: NotificationQueryView
    #: 服务端允许过滤的种类全集，前端据此渲染下拉框，不在本地抄一份会漂移的清单。
    available_kinds: tuple[str, ...]
    #: 事件表保留天数；超过这个窗口的活动已经不在了，不能当作完整历史索引。
    retention_days: int = Field(ge=1)
    # 本页是否已覆盖命中的全部行。没配游标密钥时 has_more 恒为 false，
    # 调用方靠这个字段区分「真的到底」与「服务端翻页未配置而被截断」。
    complete: bool = False


def _view(entry: FeedEntry) -> NotificationView:
    return NotificationView(
        event_id=entry.event_id, run_id=entry.run_id, seq=entry.seq, kind=entry.kind,
        job_id=entry.job_id, created_at=entry.created_at, payload=entry.payload,
    )


def register_notification_routes(app: FastAPI, *, events: EventStore, cursor_key: bytes | None = None) -> None:
    """挂载工作区通知路由。

    ``cursor_key`` 是游标的 HMAC 签名密钥；为 None 时仍然按条件过滤并返回精确
    总量，但**不发游标**——明文 cursor 可被伪造，宁可只服务首页并用
    ``complete=false`` 说明被截断，也不退回可猜测的 offset 分页。
    """

    def visible_scope(
        tenant: str, project: str, workspace: str, request: Request,
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        return scope

    @app.get(NOTIFICATIONS, response_model=NotificationPageView)
    def list_notifications(
        scope: ResourceScope = Depends(visible_scope),
        kinds: Annotated[tuple[_EVENT_KIND, ...], Query(max_length=12)] = (),
        run_id: _RUN_ID = None,
        limit: Annotated[int, Query(ge=1, le=MAX_FEED_LIMIT)] = 50,
        cursor: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
        identity: Identity = Depends(get_identity),
    ) -> NotificationPageView:
        """跨 Run 的持久活动流，过滤与翻页全部落在 SQL。

        默认只看通知级种类（``NOTIFICATION_KINDS``）；显式传 ``kinds`` 可以按
        ``EVENT_KINDS`` 全集过滤，用于把执行噪声也翻出来看。
        """
        selected = tuple(sorted(dict.fromkeys(kinds)))
        filters = NotificationQueryView(kinds=selected, run_id=run_id, limit=limit)
        available = tuple(sorted(NOTIFICATION_KINDS))
        if cursor_key is None:
            if cursor is not None:
                raise ConfigurationError("通知翻页需要配置游标签名密钥", env=IDE_CURSOR_KEY_ENV)
            page = events.feed(scope=scope, request=FeedQuery(
                kinds=selected, run_id=run_id, limit=limit,
            ))
            return NotificationPageView(
                items=tuple(_view(entry) for entry in page.items), next_cursor=None, has_more=False,
                count=page.total, total=page.total, filters=filters, available_kinds=available,
                retention_days=EVENT_RETENTION_DAYS, complete=page.total == len(page.items),
            )
        signer = CursorCodec(cursor_key)
        binding = CursorBinding(
            scope_key=scope.scope_key, subject=identity.principal.subject,
            resource=f"{scope.scope_key}/notifications", filters=filters.model_dump(mode="json"),
            sort="created_at:desc",
        )
        position = signer.decode(cursor, binding=binding) if cursor is not None else None
        page = events.feed(scope=scope, request=FeedQuery(
            kinds=selected, run_id=run_id, limit=limit,
            after_created_at=position.created_at if position is not None else None,
            after_event_id=int(position.id) if position is not None else None,
        ))
        next_cursor = None
        # 空页不得发续页游标：存储层已经保证这一点，路由再守一道，不把不一致送进响应模型。
        if page.items and page.next_event_id is not None and page.next_created_at is not None:
            next_cursor = signer.encode(
                CursorPosition(id=str(page.next_event_id), created_at=page.next_created_at), binding=binding,
            )
        return NotificationPageView(
            items=tuple(_view(entry) for entry in page.items), next_cursor=next_cursor,
            has_more=next_cursor is not None, count=page.total, total=page.total, filters=filters,
            available_kinds=available, retention_days=EVENT_RETENTION_DAYS,
            complete=page.total == len(page.items),
        )


__all__ = ["NOTIFICATIONS", "NotificationPageView", "NotificationQueryView", "NotificationView",
           "register_notification_routes"]
