"""运行元数据存储：MySQL ``platform_runs`` + 惰性报告读取。

契约：

* 状态迁移使用条件写（``PENDING -> RUNNING``、活动态 -> 终态），拒绝二次收口；
* MySQL 只存元数据与报告 ArtifactRef，**不存报告正文**；
* 列表/摘要只读状态列和 ``counts_text``；报告正文按需从 ArtifactStore 读取并校验
  checksum，MinIO 不可用时原样抛 ``StorageBackendError``（HTTP 503），不回退 SQLite；
* 启动恢复只把遗留 ``PENDING/RUNNING`` 标为 ``INTERRUPTED``，不推断成功、不重跑。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

import pymysql
from pydantic import ValidationError

from app.errors import ConfigurationError, StorageBackendError, WorkflowStateError
from app.models.artifacts import ArtifactRef
from app.models.run_record import TERMINAL_STATUSES, RunRecord
from app.persistence.platform_db import SCHEMA_VERSION, PlatformDatabase
from app.storage.artifact_store import ArtifactStore

MAX_COUNTS_LENGTH = 512
RUN_STATUSES = frozenset({"PENDING", "RUNNING", "PASSED", "FAILED", "BLOCKED", "ERROR", "INTERRUPTED"})


@dataclass(frozen=True)
class RunQuery:
    limit: int = 50
    offset: int = 0
    q: str = ""
    status: str | None = None
    sort: Literal["newest", "oldest"] = "newest"

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= 200 or self.offset < 0 or len(self.q) > 200:
            raise ValueError("运行查询范围非法")
        if self.status is not None and self.status not in RUN_STATUSES:
            raise ValueError("未登记运行状态")
        if self.sort not in {"newest", "oldest"}:
            raise ValueError("未登记运行排序")


@dataclass(frozen=True)
class RunPage:
    items: list[RunRecord]
    total: int
    status_counts: dict[str, int]


def query_runs(store: RunStore, query: RunQuery) -> RunPage:
    """SQL 存储使用数据库分页；旧注入存储保留 records 契约，不读取报告正文。"""
    query_method = getattr(store, "query", None)
    if callable(query_method):
        return query_method(query)
    stats = store.stats()
    records = store.records(limit=max(query.limit, stats.get("total", 0)))
    needle = query.q.strip().lower()
    matched = [item for item in records if not needle or needle in item.design.lower()
               or needle in item.run_id.lower()]
    counts = {status: sum(item.status == status for item in matched) for status in RUN_STATUSES}
    selected = [item for item in matched if query.status is None or item.status == query.status]
    selected.sort(key=lambda item: (item.submitted_at, item.run_id), reverse=query.sort == "newest")
    return RunPage(selected[query.offset:query.offset + query.limit], len(selected), counts)


class RunStore(Protocol):
    """v2 服务依赖的运行元数据存储协议；测试可用纯内存实现。"""

    @property
    def schema_version(self) -> int: ...

    def describe(self) -> dict[str, Any]: ...

    def create(self, record: RunRecord) -> None: ...

    def mark_running(
        self,
        run_id: str,
        *,
        started_at: datetime,
        isolation: dict[str, Any],
        environment: dict[str, Any] | None = None,
    ) -> None: ...

    def finish(
        self,
        run_id: str,
        *,
        status: str,
        finished_at: datetime,
        report_ref: dict[str, Any] | None = None,
        counts: str | None = None,
        errors: Sequence[dict[str, Any]] = (),
        history: Sequence[str] = (),
        isolation: dict[str, Any] | None = None,
        environment: dict[str, Any] | None = None,
    ) -> None: ...

    def mark_interrupted(self, message: str) -> int: ...

    def get(self, run_id: str) -> RunRecord | None: ...

    def records(self, *, limit: int = 50) -> list[RunRecord]: ...

    def count_active(self) -> int: ...

    def stats(self) -> dict[str, int]: ...

    def close(self) -> None: ...


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _naive(value: datetime) -> datetime:
    return _utc(value).replace(tzinfo=None)


def _dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _loads(text: str | None, fallback: object) -> object:
    if not text:
        return fallback
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ConfigurationError("运行记录中的 JSON 列损坏，拒绝猜测原值") from exc


def _object(text: str | None) -> dict[str, Any] | None:
    if text is None:
        return None
    value = _loads(text, {})
    if not isinstance(value, dict):
        raise ConfigurationError("运行记录中的对象列不是 JSON 对象")
    return value


def _record(row: dict[str, Any]) -> RunRecord:
    errors = _loads(row["errors_json"], [])
    history = _loads(row["history_json"], [])
    if not isinstance(errors, list) or not all(isinstance(item, dict) for item in errors):
        raise ConfigurationError("运行记录中的 errors_json 不是 JSON 对象数组")
    if not isinstance(history, list) or not all(isinstance(item, str) for item in history):
        raise ConfigurationError("运行记录中的 history_json 不是 JSON 字符串数组")
    return RunRecord(
        run_id=str(row["run_id"]),
        design=str(row["design"]),
        status=str(row["status"]),
        request=_object(row["request_json"]) or {},
        submitted_at=_utc(row["submitted_at"]),
        started_at=None if row["started_at"] is None else _utc(row["started_at"]),
        finished_at=None if row["finished_at"] is None else _utc(row["finished_at"]),
        attempt=int(row["attempt"]),
        report_ref=_object(row["report_ref_json"]),
        report=None,
        errors=tuple(errors),
        history=tuple(history),
        isolation=_object(row["isolation_json"]) or {},
        environment=_object(row.get("environment_json")),
        counts=row["counts_text"],
    )


def load_report(
    record: RunRecord,
    artifacts: ArtifactStore,
    *,
    remote_authority: bool = True,
) -> dict[str, Any] | None:
    """按需读取报告正文；远程模式必须命中 MinIO 权威副本，不能吃本地缓存。

    没有 ``report_ref`` 时返回 ``None``（进行中/阶段中止没有报告）；引用损坏或
    JSON 结构非法显式报错，不返回空字典伪装成"已读取"。
    """

    if record.report_ref is None:
        return record.report
    try:
        ref = ArtifactRef.model_validate(record.report_ref)
    except ValidationError as exc:
        raise ConfigurationError("运行记录中的报告 ArtifactRef 损坏", run_id=record.run_id) from exc
    if ref.run_id != record.run_id:
        raise ConfigurationError(
            "报告 ArtifactRef 不属于该运行", run_id=record.run_id, artifact_run_id=ref.run_id
        )
    if remote_authority and artifacts.backend is not None:
        data = artifacts.read_authoritative_bytes(ref)
    else:
        data = artifacts.read_bytes(ref)
    try:
        payload = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ConfigurationError("报告 Artifact 不是合法 JSON", run_id=record.run_id) from exc
    if not isinstance(payload, dict):
        raise ConfigurationError("报告 Artifact 的 JSON 顶层不是对象", run_id=record.run_id)
    return payload


class MySqlRunStore:
    """``platform_runs`` 的 MySQL 实现；每次操作使用独立事务连接。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    @property
    def schema_version(self) -> int:
        return SCHEMA_VERSION

    def describe(self) -> dict[str, Any]:
        return {
            "backend": "mysql",
            "schema_version": self.schema_version,
            **self._db.settings.describe(),
        }

    def create(self, record: RunRecord) -> None:
        if record.status != "PENDING":
            raise WorkflowStateError("新建记录必须是 PENDING", status=record.status)
        now = _naive(datetime.now(UTC))
        try:
            with self._db.transaction() as conn, conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO platform_runs (run_id, design, status, request_json,"
                    " submitted_at, attempt, errors_json, history_json, isolation_json,"
                    " created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        record.run_id,
                        record.design,
                        record.status,
                        _dumps(record.request),
                        _naive(record.submitted_at),
                        record.attempt,
                        "[]",
                        "[]",
                        _dumps(record.isolation),
                        now,
                        now,
                    ),
                )
        except pymysql.err.IntegrityError as exc:
            if exc.args and exc.args[0] == 1062:
                raise ConfigurationError(
                    "run_id 已存在，拒绝覆盖历史记录", run_id=record.run_id
                ) from exc
            raise StorageBackendError("写入运行记录失败", run_id=record.run_id, error=str(exc)) from exc
        except pymysql.MySQLError as exc:
            raise StorageBackendError("写入运行记录失败", run_id=record.run_id, error=str(exc)) from exc

    def mark_running(
        self,
        run_id: str,
        *,
        started_at: datetime,
        isolation: dict[str, Any],
        environment: dict[str, Any] | None = None,
    ) -> None:
        assignments = [
            "status='RUNNING'",
            "started_at=%s",
            "isolation_json=%s",
            "updated_at=%s",
        ]
        values: list[object] = [
            _naive(started_at),
            _dumps(isolation),
            _naive(datetime.now(UTC)),
        ]
        if environment is not None:
            assignments.insert(3, "environment_json=%s")
            values.insert(2, _dumps(environment))
        values.append(run_id)
        try:
            with self._db.transaction() as conn, conn.cursor() as cursor:
                cursor.execute(
                    f"UPDATE platform_runs SET {', '.join(assignments)}"
                    " WHERE run_id=%s AND status='PENDING'",
                    values,
                )
                changed = cursor.rowcount
        except pymysql.MySQLError as exc:
            raise StorageBackendError("标记运行失败", run_id=run_id, error=str(exc)) from exc
        if changed != 1:
            raise WorkflowStateError("记录不在 PENDING，拒绝标记为 RUNNING", run_id=run_id)

    def finish(
        self,
        run_id: str,
        *,
        status: str,
        finished_at: datetime,
        report_ref: dict[str, Any] | None = None,
        counts: str | None = None,
        errors: Sequence[dict[str, Any]] = (),
        history: Sequence[str] = (),
        isolation: dict[str, Any] | None = None,
        environment: dict[str, Any] | None = None,
    ) -> None:
        if status not in TERMINAL_STATUSES:
            raise WorkflowStateError("收口状态必须是终态", status=status)
        if counts is not None and len(counts) > MAX_COUNTS_LENGTH:
            raise ConfigurationError("运行计数摘要超过数据库列长度", limit=MAX_COUNTS_LENGTH)
        assignments = [
            "status=%s",
            "finished_at=%s",
            "report_ref_json=%s",
            "counts_text=%s",
            "errors_json=%s",
            "history_json=%s",
            "updated_at=%s",
        ]
        values: list[object] = [
            status,
            _naive(finished_at),
            None if report_ref is None else _dumps(report_ref),
            counts,
            _dumps(list(errors)),
            _dumps(list(history)),
            _naive(datetime.now(UTC)),
        ]
        if isolation is not None:
            assignments.append("isolation_json=%s")
            values.append(_dumps(isolation))
        if environment is not None:
            assignments.append("environment_json=%s")
            values.append(_dumps(environment))
        values.append(run_id)
        try:
            with self._db.transaction() as conn, conn.cursor() as cursor:
                cursor.execute(
                    f"UPDATE platform_runs SET {', '.join(assignments)}"
                    " WHERE run_id=%s AND status IN ('PENDING','RUNNING')",
                    values,
                )
                changed = cursor.rowcount
        except pymysql.MySQLError as exc:
            raise StorageBackendError("收口运行记录失败", run_id=run_id, error=str(exc)) from exc
        if changed != 1:
            raise WorkflowStateError("记录已收口或不存在，拒绝二次写入", run_id=run_id)

    def mark_interrupted(self, message: str) -> int:
        changed = 0
        moment = _naive(datetime.now(UTC))
        try:
            with self._db.transaction() as conn, conn.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM platform_runs WHERE status IN ('PENDING','RUNNING') FOR UPDATE"
                )
                rows = list(cursor.fetchall())
                for row in rows:
                    record = _record(row)
                    cursor.execute(
                        "UPDATE platform_runs SET status='INTERRUPTED', finished_at=%s,"
                        " errors_json=%s, history_json=%s, updated_at=%s"
                        " WHERE run_id=%s AND status IN ('PENDING','RUNNING')",
                        (
                            moment,
                            _dumps([*record.errors, {"code": "INTERRUPTED", "message": message}]),
                            _dumps([*record.history, message]),
                            moment,
                            record.run_id,
                        ),
                    )
                    changed += int(cursor.rowcount)
        except pymysql.MySQLError as exc:
            raise StorageBackendError("恢复中断运行失败", error=str(exc)) from exc
        return changed

    def get(self, run_id: str) -> RunRecord | None:
        try:
            with self._db.connection() as conn, conn.cursor() as cursor:
                cursor.execute("SELECT * FROM platform_runs WHERE run_id=%s", (run_id,))
                row = cursor.fetchone()
        except pymysql.MySQLError as exc:
            raise StorageBackendError("查询运行记录失败", run_id=run_id, error=str(exc)) from exc
        return None if row is None else _record(row)

    def records(self, *, limit: int = 50) -> list[RunRecord]:
        if limit < 0:
            raise ValueError("limit 不能为负数")
        try:
            with self._db.connection() as conn, conn.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM platform_runs ORDER BY submitted_at DESC, run_id DESC LIMIT %s",
                    (limit,),
                )
                rows = list(cursor.fetchall())
        except pymysql.MySQLError as exc:
            raise StorageBackendError("查询运行列表失败", error=str(exc)) from exc
        return [_record(row) for row in rows]

    def query(self, query: RunQuery) -> RunPage:
        """同一事务内统计与分页；固定排序白名单，用户文本只作绑定参数。"""
        clauses: list[str] = []
        params: list[object] = []
        needle = query.q.strip().lower()
        if needle:
            escaped = needle.replace("=", "==").replace("%", "=%").replace("_", "=_")
            clauses.append("(LOWER(design) LIKE %s ESCAPE '=' OR LOWER(run_id) LIKE %s ESCAPE '=')")
            params.extend((f"%{escaped}%", f"%{escaped}%"))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        direction = "DESC" if query.sort == "newest" else "ASC"
        try:
            with self._db.connection() as conn, conn.cursor() as cursor:
                cursor.execute(
                    "SELECT status, COUNT(*) AS total FROM platform_runs" + where + " GROUP BY status",
                    tuple(params),
                )
                counts = {str(row["status"]): int(row["total"]) for row in cursor.fetchall()}
                if query.status is not None:
                    where += " AND status=%s" if where else " WHERE status=%s"
                    params.append(query.status)
                cursor.execute(
                    "SELECT * FROM platform_runs" + where
                    + f" ORDER BY submitted_at {direction}, run_id {direction} LIMIT %s OFFSET %s",
                    (*params, query.limit, query.offset),
                )
                rows = list(cursor.fetchall())
        except pymysql.MySQLError as exc:
            raise StorageBackendError("查询运行分页失败", error=str(exc)) from exc
        total = sum(counts.values()) if query.status is None else counts.get(query.status, 0)
        return RunPage([_record(row) for row in rows], total, counts)

    def count_active(self) -> int:
        try:
            with self._db.connection() as conn, conn.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) AS total FROM platform_runs"
                    " WHERE status IN ('PENDING','RUNNING')"
                )
                row = cursor.fetchone() or {"total": 0}
        except pymysql.MySQLError as exc:
            raise StorageBackendError("查询活动运行数失败", error=str(exc)) from exc
        return int(row["total"])

    def stats(self) -> dict[str, int]:
        try:
            with self._db.connection() as conn, conn.cursor() as cursor:
                cursor.execute("SELECT status, COUNT(*) AS total FROM platform_runs GROUP BY status")
                rows = list(cursor.fetchall())
        except pymysql.MySQLError as exc:
            raise StorageBackendError("查询运行统计失败", error=str(exc)) from exc
        counts = {str(row["status"]): int(row["total"]) for row in rows}
        return {"total": sum(counts.values()), **counts}

    def close(self) -> None:
        """每次操作自带连接；保留方法以统一服务生命周期。"""


__all__ = ["MAX_COUNTS_LENGTH", "MySqlRunStore", "RunPage", "RunQuery", "RunStore", "load_report", "query_runs"]
