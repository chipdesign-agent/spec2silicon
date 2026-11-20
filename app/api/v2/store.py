"""v2 独立运行状态库（SQLite）：记录只增不删，重启不推断成功。

约定：

* 与旧 API 的进程内记录完全分开：旧 ``/runs`` 语义不变，本库只服务 ``/v2``；
* 启动时把遗留 ``PENDING`` / ``RUNNING`` 标成 ``INTERRUPTED`` 并追加一条说明，
  **不据旧文件推断成功、不自动重跑**；
* 没有删除/覆盖接口：记录只增不删，避免"历史被改写"；
* 每次操作独立连接（API 线程与 worker 线程共用实例也安全），schema 由
  ``PRAGMA user_version`` 单版本校验；0 且有表一律拒绝接管。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.errors import ConfigurationError, WorkflowStateError

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE runs (
    run_id       TEXT PRIMARY KEY,
    design       TEXT NOT NULL,
    status       TEXT NOT NULL,
    request      TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    started_at   TEXT,
    finished_at  TEXT,
    report_ref   TEXT,
    report       TEXT,
    errors       TEXT NOT NULL DEFAULT '[]',
    history      TEXT NOT NULL DEFAULT '[]',
    isolation    TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX runs_status ON runs(status);
CREATE INDEX runs_submitted ON runs(submitted_at DESC);
"""

ACTIVE_STATUSES: frozenset[str] = frozenset({"PENDING", "RUNNING"})
TERMINAL_STATUSES: frozenset[str] = frozenset(
    {"PASSED", "FAILED", "BLOCKED", "INTERRUPTED", "ERROR"}
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _loads(text: str | None, fallback: object) -> object:
    if not text:
        return fallback
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:  # pragma: no cover - 只有库被外部改写才会发生
        raise ConfigurationError("状态库中的 JSON 列损坏，拒绝猜测原值") from exc


def _stamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:  # pragma: no cover - 同上
        raise ConfigurationError("状态库中的时间戳非法") from exc


@dataclass(frozen=True)
class RunRecord:
    """一次 v2 运行的状态快照（请求与报告都是结构化字典，不含日志全文）。"""

    run_id: str
    design: str
    status: str
    request: dict
    submitted_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    report_ref: dict | None = None
    report: dict | None = None
    errors: tuple[dict, ...] = ()
    history: tuple[str, ...] = ()
    isolation: dict = field(default_factory=dict)


def _object(text: str | None) -> dict | None:
    """可空 JSON 对象列；损坏时由 :func:`_loads` 拒绝，而不是返回空字典。"""
    if text is None:
        return None
    value = _loads(text, {})
    if not isinstance(value, dict):  # pragma: no cover - 只有库被外部改写才会发生
        raise ConfigurationError("状态库中的对象列不是 JSON 对象")
    return value


def _record(row: sqlite3.Row) -> RunRecord:
    return RunRecord(
        run_id=row["run_id"],
        design=row["design"],
        status=row["status"],
        request=_object(row["request"]) or {},
        submitted_at=_stamp(row["submitted_at"]),  # type: ignore[arg-type]
        started_at=_stamp(row["started_at"]),
        finished_at=_stamp(row["finished_at"]),
        report_ref=_object(row["report_ref"]),
        report=_object(row["report"]),
        errors=tuple(_loads(row["errors"], [])),  # type: ignore[arg-type]
        history=tuple(_loads(row["history"], [])),  # type: ignore[arg-type]
        isolation=_object(row["isolation"]) or {},
    )


class V2RunStore:
    """单文件 SQLite 状态库；构造时即校验/建立 schema。"""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path).expanduser()
        if self._path.is_symlink():
            raise ConfigurationError("v2 状态库不允许是符号链接", path=str(self._path))
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._session():
            pass  # 只做 schema 初始化/校验

    # ------------------------------------------------------------------ 连接

    @property
    def path(self) -> Path:
        return self._path

    @property
    def schema_version(self) -> int:
        with self._session() as conn:
            return int(conn.execute("PRAGMA user_version").fetchone()[0])

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self._path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            try:
                self._ensure_schema(conn)
                yield conn
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def _ensure_schema(conn: sqlite3.Connection) -> None:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        if version == 0:
            if tables:
                raise ConfigurationError(
                    "状态库存在未版本化的表，拒绝接管（需要人工迁移）", tables=tables
                )
            conn.executescript(SCHEMA)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.commit()
            return
        if version != SCHEMA_VERSION:
            raise ConfigurationError(
                "状态库 schema 版本不受支持", version=version, expected=SCHEMA_VERSION
            )

    # ------------------------------------------------------------------ 写入

    def create(self, record: RunRecord) -> None:
        if record.status != "PENDING":
            raise WorkflowStateError("新建记录必须是 PENDING", status=record.status)
        try:
            with self._session() as conn:
                conn.execute(
                    "INSERT INTO runs (run_id, design, status, request, submitted_at,"
                    " started_at, finished_at, report_ref, report, errors, history, isolation)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        record.run_id,
                        record.design,
                        record.status,
                        _dumps(record.request),
                        record.submitted_at.isoformat(),
                        None,
                        None,
                        None,
                        None,
                        _dumps(list(record.errors)),
                        _dumps(list(record.history)),
                        _dumps(record.isolation),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise ConfigurationError(
                "run_id 已存在，拒绝覆盖历史记录", run_id=record.run_id
            ) from exc

    def mark_running(self, run_id: str, *, started_at: datetime, isolation: dict) -> None:
        with self._session() as conn:
            cursor = conn.execute(
                "UPDATE runs SET status='RUNNING', started_at=?, isolation=?"
                " WHERE run_id=? AND status='PENDING'",
                (started_at.isoformat(), _dumps(isolation), run_id),
            )
            if cursor.rowcount != 1:
                raise WorkflowStateError("记录不在 PENDING，拒绝标记为 RUNNING", run_id=run_id)

    def finish(
        self,
        run_id: str,
        *,
        status: str,
        finished_at: datetime,
        report_ref: dict | None = None,
        report: dict | None = None,
        errors: Sequence[dict] = (),
        history: Sequence[str] = (),
        isolation: dict | None = None,
    ) -> None:
        if status not in TERMINAL_STATUSES:
            raise WorkflowStateError("收口状态必须是终态", status=status)
        assignments = [
            "status=?",
            "finished_at=?",
            "report_ref=?",
            "report=?",
            "errors=?",
            "history=?",
        ]
        values: list[object] = [
            status,
            finished_at.isoformat(),
            None if report_ref is None else _dumps(report_ref),
            None if report is None else _dumps(report),
            _dumps(list(errors)),
            _dumps(list(history)),
        ]
        if isolation is not None:
            assignments.append("isolation=?")
            values.append(_dumps(isolation))
        values.append(run_id)
        with self._session() as conn:
            cursor = conn.execute(
                f"UPDATE runs SET {', '.join(assignments)}"
                " WHERE run_id=? AND status IN ('PENDING', 'RUNNING')",
                values,
            )
            if cursor.rowcount != 1:
                raise WorkflowStateError("记录已收口或不存在，拒绝二次写入", run_id=run_id)

    def mark_interrupted(self, message: str) -> int:
        """启动恢复：把遗留活动记录标成 INTERRUPTED；不推断、不重跑。"""
        changed = 0
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM runs WHERE status IN ('PENDING', 'RUNNING')"
            ).fetchall()
            for row in rows:
                record = _record(row)
                errors = (*record.errors, {"code": "INTERRUPTED", "message": message})
                history = (*record.history, message)
                conn.execute(
                    "UPDATE runs SET status='INTERRUPTED', finished_at=?, errors=?, history=?"
                    " WHERE run_id=?",
                    (_now(), _dumps(list(errors)), _dumps(list(history)), record.run_id),
                )
                changed += 1
        return changed

    # ------------------------------------------------------------------ 读取

    def get(self, run_id: str) -> RunRecord | None:
        with self._session() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return None if row is None else _record(row)

    def records(self, *, limit: int = 50) -> list[RunRecord]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY submitted_at DESC, run_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_record(row) for row in rows]

    def count_active(self) -> int:
        with self._session() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM runs WHERE status IN ('PENDING', 'RUNNING')"
            ).fetchone()
        return int(row[0])

    def stats(self) -> dict[str, int]:
        with self._session() as conn:
            rows = conn.execute("SELECT status, COUNT(*) FROM runs GROUP BY status").fetchall()
        counts = {str(row[0]): int(row[1]) for row in rows}
        return {"total": sum(counts.values()), **counts}

    def close(self) -> None:
        """每个操作自带连接，这里不需要关闭连接；保留方法以便统一生命周期。"""


__all__ = [
    "ACTIVE_STATUSES",
    "RunRecord",
    "SCHEMA_VERSION",
    "TERMINAL_STATUSES",
    "V2RunStore",
]
