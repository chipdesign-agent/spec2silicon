"""事件流（C 批）：outbox 同事务写入、run 内单调 seq、SSE 帧格式化。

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
    "EventStore",
    "RunEvent",
    "format_keepalive",
    "parse_last_event_id",
]
