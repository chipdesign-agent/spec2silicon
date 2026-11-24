"""纯内存 RunStore：服务层单测使用，不连接 MySQL。"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from app.errors import ConfigurationError, WorkflowStateError
from app.models.run_record import TERMINAL_STATUSES, RunRecord
from app.persistence.run_store import MAX_COUNTS_LENGTH, RunStore


class MemoryRunStore:
    """与 MySqlRunStore 相同的条件写语义，用于不依赖基础设施的单元测试。"""

    schema_version = 1

    def __init__(self) -> None:
        self._items: dict[str, RunRecord] = {}
        self._lock = threading.RLock()

    def describe(self) -> dict[str, Any]:
        return {
            "backend": "memory",
            "schema_version": self.schema_version,
            "profile": "test",
            "database": "memory-test",
        }

    def create(self, record: RunRecord) -> None:
        if record.status != "PENDING":
            raise WorkflowStateError("新建记录必须是 PENDING", status=record.status)
        with self._lock:
            if record.run_id in self._items:
                raise ConfigurationError(
                    "run_id 已存在，拒绝覆盖历史记录", run_id=record.run_id
                )
            self._items[record.run_id] = record

    def mark_running(
        self,
        run_id: str,
        *,
        started_at: datetime,
        isolation: dict[str, Any],
        environment: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            record = self._items.get(run_id)
            if record is None or record.status != "PENDING":
                raise WorkflowStateError(
                    "记录不在 PENDING，拒绝标记为 RUNNING", run_id=run_id
                )
            self._items[run_id] = replace(
                record,
                status="RUNNING",
                started_at=started_at,
                isolation=dict(isolation),
                environment=None if environment is None else dict(environment),
            )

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
            raise ConfigurationError(
                "运行计数摘要超过数据库列长度", limit=MAX_COUNTS_LENGTH
            )
        with self._lock:
            record = self._items.get(run_id)
            if record is None or record.status not in {"PENDING", "RUNNING"}:
                raise WorkflowStateError(
                    "记录已收口或不存在，拒绝二次写入", run_id=run_id
                )
            self._items[run_id] = replace(
                record,
                status=status,
                finished_at=finished_at,
                report_ref=None if report_ref is None else dict(report_ref),
                counts=counts,
                errors=tuple(dict(item) for item in errors),
                history=tuple(history),
                isolation=record.isolation if isolation is None else dict(isolation),
                environment=(
                    record.environment
                    if environment is None
                    else dict(environment)
                ),
            )

    def mark_interrupted(self, message: str) -> int:
        moment = datetime.now(UTC)
        with self._lock:
            changed = 0
            for run_id, record in tuple(self._items.items()):
                if record.status not in {"PENDING", "RUNNING"}:
                    continue
                self._items[run_id] = replace(
                    record,
                    status="INTERRUPTED",
                    finished_at=moment,
                    errors=(*record.errors, {"code": "INTERRUPTED", "message": message}),
                    history=(*record.history, message),
                )
                changed += 1
            return changed

    def get(self, run_id: str) -> RunRecord | None:
        with self._lock:
            return self._items.get(run_id)

    def records(self, *, limit: int = 50) -> list[RunRecord]:
        if limit < 0:
            raise ValueError("limit 不能为负数")
        with self._lock:
            items = sorted(
                self._items.values(),
                key=lambda item: (item.submitted_at, item.run_id),
                reverse=True,
            )
            return list(items[:limit])

    def count_active(self) -> int:
        with self._lock:
            return sum(
                record.status in {"PENDING", "RUNNING"}
                for record in self._items.values()
            )

    def stats(self) -> dict[str, int]:
        with self._lock:
            counts: dict[str, int] = {}
            for record in self._items.values():
                counts[record.status] = counts.get(record.status, 0) + 1
            return {"total": sum(counts.values()), **counts}

    def close(self) -> None:
        """内存实现无需释放连接。"""


__all__ = ["MemoryRunStore", "RunStore"]
