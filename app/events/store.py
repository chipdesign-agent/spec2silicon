"""事件流（C 批）：outbox 同事务写入、run 内单调 seq、SSE 帧格式化。

读取侧有两种形状：单 Run 的 ``seq`` 回放（实时控制台）与工作区跨 Run 的
:meth:`EventStore.feed`（持久通知流）；两者读的都是同一批落库行。

约束：

* 事件只承载脱敏小对象与引用（ArtifactRef/URL），完整日志与波形不进事件表；
* ``seq`` 在 run 内单调递增，由 ``platform_run_cursors`` 单行串行化；
* 同一 MySQL 事务里写状态与事件，避免“状态变了但事件丢了”；
* 保留 7 天由运维调用 :meth:`EventStore.prune`，不自动清理。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field

from app.errors import InvalidRequestError, StorageBackendError
from app.persistence.platform_db import PlatformDatabase
from app.security.redaction import redact_locations_value, sensitive_key
from app.security.scope import ResourceScope

#: 单条事件负载上限：事件是小对象，不是日志容器。
MAX_EVENT_PAYLOAD_BYTES = 8 * 1024
#: 默认保留 7 天。
EVENT_RETENTION_DAYS = 7

#: 事件种类（写入方必须在此集合内，避免自由字符串漂移）。
EVENT_KINDS = frozenset(
    {
        "job_queued",
        "job_claimed",
        "job_running",
        "job_finished",
        "stage_published",
        "run_manifest_published",
        "execution_started",
        "execution_stopped",
        "resource_sample",
        "resource_issue",
        "tool_fallback",
        "tool_blocked",
        "recovery_attempt",
        "session_revoked",
        "debug_updated",
        "patch_proposed",
        "patch_updated",
        "patch_decided",
        "run_child_created",
        "repair_canceled",
    }
)

#: 负载里出现这些键名一律拒绝（防止凭据进入事件表）。
_FORBIDDEN_KEYS = frozenset(
    {"password", "secret", "token", "authorization", "cookie", "credential", "private_key"}
)

#: 通知流默认呈现的事件种类：用户离开页面后仍然需要知道的事实。
#:
#: * 只列**当前确有写入方**的种类。``tool_fallback`` / ``tool_blocked`` / ``session_revoked``
#:   虽然在 :data:`EVENT_KINDS` 里登记过，但仓库内没有任何写入点，放进默认清单会让
#:   前端显示永远不可能命中的过滤项；
#: * ``job_*`` / ``execution_*`` / ``stage_published`` / ``resource_sample`` 是机器粒度的
#:   执行噪声，留在 Run 实时控制台里看，不算通知。
NOTIFICATION_KINDS: frozenset[str] = frozenset(
    {
        "run_manifest_published",
        "debug_updated",
        "patch_proposed",
        "patch_updated",
        "patch_decided",
        "run_child_created",
        "repair_canceled",
        "recovery_attempt",
    }
)

#: 通知流按 ``(created_at, event_id)`` 倒序翻页；单页上限与工作区 Run 索引一致。
MAX_FEED_LIMIT = 100


class RunEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    seq: int = Field(ge=1)
    kind: str
    payload: dict[str, object] = Field(default_factory=dict)
    job_id: str | None = None
    created_at: datetime

    def as_sse(self) -> str:
        body = json.dumps(
            {
                "run_id": self.run_id,
                "seq": self.seq,
                "kind": self.kind,
                # 输出前再脱敏一次：历史行可能早于脱敏上线，不改原表也不回显位置信息
                "payload": redact_locations_value(self.payload),
                "job_id": self.job_id,
                "created_at": self.created_at.isoformat(),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return f"id: {self.seq}\nevent: {self.kind}\ndata: {body}\n\n"


class FeedEntry(BaseModel):
    """通知流的一行：持久事件行的只读投影，额外携带全局主键作为游标坐标。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: int = Field(ge=1)
    run_id: str
    seq: int = Field(ge=1)
    kind: str
    job_id: str | None = None
    payload: dict[str, object] = Field(default_factory=dict)
    created_at: datetime


class FeedQuery(BaseModel):
    """工作区级通知流查询；``kinds`` 为空时用 :data:`NOTIFICATION_KINDS`。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kinds: tuple[str, ...] = ()
    run_id: str | None = None
    after_created_at: datetime | None = None
    after_event_id: int | None = Field(default=None, ge=1)
    limit: int = Field(default=50, ge=1, le=MAX_FEED_LIMIT)


class FeedPage(BaseModel):
    """一页通知与对同一组过滤恒定的总量；游标坐标不参与 ``total``。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[FeedEntry, ...] = ()
    total: int = Field(ge=0)
    next_created_at: datetime | None = None
    next_event_id: int | None = Field(default=None, ge=1)


def _sensitive_path(payload: object) -> str | None:
    """递归查找凭据键；返回命中的键路径，未命中返回 ``None``。"""

    if isinstance(payload, dict):
        for key, value in payload.items():
            if sensitive_key(key):
                return str(key)
            nested = _sensitive_path(value)
            if nested is not None:
                return f"{key}.{nested}"
    elif isinstance(payload, (list, tuple)):
        for index, item in enumerate(payload):
            nested = _sensitive_path(item)
            if nested is not None:
                return f"[{index}].{nested}"
    return None


def _validate_payload(payload: dict[str, object]) -> str:
    if not isinstance(payload, dict):
        raise InvalidRequestError("事件负载必须是对象")
    hit = _sensitive_path(payload)
    if hit is not None:
        raise InvalidRequestError("事件负载不得包含凭据字段", key=hit)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(encoded.encode("utf-8")) > MAX_EVENT_PAYLOAD_BYTES:
        raise InvalidRequestError(
            "事件负载超出上限", limit=MAX_EVENT_PAYLOAD_BYTES, size=len(encoded.encode("utf-8"))
        )
    return encoded


class EventStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    # ------------------------------------------------------------------ 写入

    def append(
        self,
        conn,
        *,
        scope: ResourceScope,
        run_id: str,
        kind: str,
        payload: dict[str, object] | None = None,
        job_id: str | None = None,
        now: datetime | None = None,
    ) -> RunEvent:
        """在调用方事务内追加事件（状态与事件同事务）。"""

        if not scope.executable:
            raise InvalidRequestError("事件只能挂在工作区级作用域")
        if kind not in EVENT_KINDS:
            raise InvalidRequestError("未登记的事件类型", kind=kind)
        moment = now or datetime.now(UTC)
        # 写入即脱敏：位置/连接串/暂存路径不进入事件表（原始 Artifact 不受影响）。
        cleaned = redact_locations_value(payload or {})
        body = _validate_payload(cleaned)
        seq = self._next_seq(conn, run_id)
        self._db.execute(
            conn,
            "INSERT INTO platform_run_events "
            "(scope_key, tenant_id, project_id, workspace_id, owner_subject, run_id, job_id, "
            " seq, kind, payload_json, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                scope.scope_key,
                scope.tenant,
                scope.project,
                scope.workspace,
                scope.owner,
                run_id,
                job_id,
                seq,
                kind,
                body,
                moment.replace(tzinfo=None),
            ),
        )
        return RunEvent(
            run_id=run_id,
            seq=seq,
            kind=kind,
            payload=cleaned,
            job_id=job_id,
            created_at=moment,
        )

    def append_now(
        self,
        *,
        scope: ResourceScope,
        run_id: str,
        kind: str,
        payload: dict[str, object] | None = None,
        job_id: str | None = None,
        now: datetime | None = None,
    ) -> RunEvent:
        with self._db.transaction() as conn:
            return self.append(
                conn,
                scope=scope,
                run_id=run_id,
                kind=kind,
                payload=payload,
                job_id=job_id,
                now=now,
            )

    def _next_seq(self, conn, run_id: str) -> int:
        changed = self._db.execute(
            conn,
            "UPDATE platform_run_cursors SET last_seq=LAST_INSERT_ID(last_seq + 1) "
            " WHERE run_id = %s",
            (run_id,),
        )
        if changed == 1:
            row = self._db.fetch_one(conn, "SELECT LAST_INSERT_ID() AS seq", ())
            if row is None:  # pragma: no cover - 紧跟 UPDATE
                raise StorageBackendError("无法取得事件 seq", run_id=run_id)
            return int(row["seq"])
        try:
            self._db.execute(
                conn,
                "INSERT INTO platform_run_cursors (run_id, last_seq) VALUES (%s, 1)",
                (run_id,),
            )
            return 1
        except StorageBackendError as exc:
            # 并发插入失败：重新竞争已有行，仍然是单事务内串行。
            changed = self._db.execute(
                conn,
                "UPDATE platform_run_cursors SET last_seq=LAST_INSERT_ID(last_seq + 1) "
                " WHERE run_id = %s",
                (run_id,),
            )
            if changed != 1:
                raise
            row = self._db.fetch_one(conn, "SELECT LAST_INSERT_ID() AS seq", ())
            if row is None:  # pragma: no cover
                raise StorageBackendError("无法取得事件 seq", run_id=run_id) from exc
            return int(row["seq"])

    # ------------------------------------------------------------------ 读取

    def list(
        self,
        *,
        scope: ResourceScope,
        run_id: str,
        after_seq: int = 0,
        limit: int = 200,
    ) -> tuple[RunEvent, ...]:
        if not 1 <= limit <= 500:
            raise InvalidRequestError("limit 必须在 1..500", limit=limit)
        if after_seq < 0:
            raise InvalidRequestError("after_seq 不能为负")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT run_id, seq, kind, payload_json, job_id, created_at "
                "  FROM platform_run_events "
                " WHERE scope_key = %s AND run_id = %s AND seq > %s "
                " ORDER BY seq LIMIT %s",
                (scope.scope_key, run_id, after_seq, limit),
            )
        return tuple(_event(row) for row in rows)

    def feed(self, *, scope: ResourceScope, request: FeedQuery) -> FeedPage:
        """工作区级通知流：把同事务落库的事件行按时间倒序聚合出一页。

        这里**不建第二份通知账**：持久真相就是与状态同事务写入的
        ``platform_run_events``，本方法只是把读取形状从“单个 run + seq”换成
        “整个工作区 + 时间倒序”。
        游标是 ``(created_at, event_id)`` 而不用 offset；``total`` 只对过滤条件
        恒定、与游标无关，调用方可据此校验是否漏页。
        """
        if not scope.executable:
            raise InvalidRequestError("通知流只能挂在工作区级作用域")
        if not 1 <= request.limit <= MAX_FEED_LIMIT:
            raise InvalidRequestError("limit 必须在 1..100", limit=request.limit)
        if (request.after_created_at is None) != (request.after_event_id is None):
            raise InvalidRequestError("通知游标必须同时给出时间与事件主键")
        kinds = tuple(dict.fromkeys(request.kinds)) or tuple(sorted(NOTIFICATION_KINDS))
        unknown = set(kinds) - EVENT_KINDS
        if unknown:
            raise InvalidRequestError("未登记的事件类型", kinds=sorted(unknown))
        where = ["scope_key=%s", f"kind IN ({','.join(['%s'] * len(kinds))})"]
        params: list[object] = [scope.scope_key, *kinds]
        if request.run_id is not None:
            where.append("run_id=%s")
            params.append(request.run_id)
        # 游标之前的条件才是“过滤”：total 必须对同一组过滤恒定，否则越翻总量越小。
        filter_clause = " AND ".join(where)
        filter_params = tuple(params)
        if request.after_created_at is not None and request.after_event_id is not None:
            moment = request.after_created_at.astimezone(UTC).replace(tzinfo=None)
            where.append("(created_at<%s OR (created_at=%s AND event_id<%s))")
            params.extend([moment, moment, request.after_event_id])
        clause = " AND ".join(where)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT event_id, run_id, seq, kind, job_id, payload_json, created_at "
                "  FROM platform_run_events "
                f" WHERE {clause} ORDER BY created_at DESC, event_id DESC LIMIT %s",
                (*params, request.limit + 1),
            )
            total = self._db.fetch_one(
                conn, f"SELECT COUNT(*) AS total FROM platform_run_events WHERE {filter_clause}",
                filter_params,
            )
        if total is None:
            raise StorageBackendError("无法统计工作区通知总量")
        items = tuple(_entry(row) for row in rows[: request.limit])
        # 只有多探到一行才说明后面还有；恰好满页不造假游标。
        last = rows[len(items) - 1] if len(rows) > len(items) and items else None
        return FeedPage(
            items=items, total=int(total["total"]),
            next_created_at=None if last is None else _aware(last["created_at"]),
            next_event_id=None if last is None else int(last["event_id"]),
        )

    def latest_seq(self, *, scope: ResourceScope, run_id: str) -> int:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT last_seq FROM platform_run_cursors WHERE run_id = %s",
                (run_id,),
            )
        return 0 if row is None else int(row["last_seq"])

    def prune(self, *, now: datetime | None = None, days: int = EVENT_RETENTION_DAYS) -> int:
        if days < 1:
            raise InvalidRequestError("days 必须为正数", days=days)
        moment = now or datetime.now(UTC)
        cutoff = (moment - timedelta(days=days)).replace(tzinfo=None)
        with self._db.transaction() as conn:
            return self._db.execute(
                conn,
                "DELETE FROM platform_run_events WHERE created_at < %s",
                (cutoff,),
            )


def _aware(value: object) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    return datetime.fromisoformat(str(value)).replace(tzinfo=UTC)


def _event(row: dict[str, object]) -> RunEvent:
    raw = json.loads(str(row["payload_json"]))
    return RunEvent(
        run_id=str(row["run_id"]),
        seq=int(row["seq"]),  # type: ignore[arg-type]
        kind=str(row["kind"]),
        payload=raw if isinstance(raw, dict) else {},
        job_id=None if row["job_id"] is None else str(row["job_id"]),
        created_at=_aware(row["created_at"]),
    )


def _entry(row: dict[str, object]) -> FeedEntry:
    raw = json.loads(str(row["payload_json"]))
    return FeedEntry(
        event_id=int(row["event_id"]),  # type: ignore[arg-type]
        run_id=str(row["run_id"]),
        seq=int(row["seq"]),  # type: ignore[arg-type]
        kind=str(row["kind"]),
        # 读取侧再脱敏一次：历史行可能早于脱敏上线，与 ``RunEvent.as_sse`` 同口径。
        payload=redact_locations_value(raw if isinstance(raw, dict) else {}),
        job_id=None if row["job_id"] is None else str(row["job_id"]),
        created_at=_aware(row["created_at"]),
    )


def format_keepalive() -> str:
    return ": keepalive\n\n"


def parse_last_event_id(value: str | None) -> int:
    if not value:
        return 0
    text = value.strip()
    if not text.isdigit():
        raise InvalidRequestError("Last-Event-ID 必须是整数 seq")
    return int(text)


__all__ = [
    "EVENT_KINDS",
    "EVENT_RETENTION_DAYS",
    "MAX_EVENT_PAYLOAD_BYTES",
    "MAX_FEED_LIMIT",
    "NOTIFICATION_KINDS",
    "EventStore",
    "FeedEntry",
    "FeedPage",
    "FeedQuery",
    "RunEvent",
    "format_keepalive",
    "parse_last_event_id",
]
