"""Keyset-paginated view over verification and ORFS runs for one design."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.errors import InvalidRequestError, StorageBackendError
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope


@dataclass(frozen=True)
class DesignTimelinePage:
    items: tuple[dict[str, Any], ...]
    total: int
    has_more: bool
    next_created_at: datetime | None
    next_run_id: str | None


def _like(value: str) -> str:
    escaped = value.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class DesignRunTimelineStore:
    """Merge run metadata only; each run type keeps its own authoritative evidence store."""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database

    def page(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        states: tuple[str, ...],
        query: str | None,
        oldest_first: bool,
        limit: int,
        after_created_at: datetime | None = None,
        after_run_id: str | None = None,
    ) -> DesignTimelinePage:
        if not scope.executable or not 1 <= limit <= 100:
            raise InvalidRequestError("A workspace and valid timeline page size are required")
        if (after_created_at is None) != (after_run_id is None):
            raise InvalidRequestError("Timeline cursor requires both timestamp and run ID")

        union = (
            "SELECT r.run_id,'verification' AS run_kind,r.design_id,r.design_revision_id,r.state,"
            "CONCAT(r.workflow_id,'@',r.workflow_version) AS flow,r.runtime_profile,NULL AS platform,"
            "r.created_at,r.finished_at,(r.manifest_ref_json IS NOT NULL) AS result_available "
            "FROM platform_unified_runs r WHERE r.scope_key=%s AND r.design_id=%s "
            "UNION ALL "
            "SELECT o.run_id,'implementation' AS run_kind,o.design_id,o.revision_id AS design_revision_id,"
            "UPPER(o.status) AS state,'ORFS' AS flow,NULL AS runtime_profile,o.platform,"
            "o.created_at,o.finished_at,(o.report_json IS NOT NULL) AS result_available "
            "FROM platform_orfs_runs o WHERE o.scope_key=%s AND o.design_id=%s"
        )
        where: list[str] = ["1=1"]
        filters: list[object] = [scope.scope_key, design_id, scope.scope_key, design_id]
        if states:
            unique_states = tuple(dict.fromkeys(state.upper() for state in states))
            where.append(f"t.state IN ({','.join(['%s'] * len(unique_states))})")
            filters.extend(unique_states)
        if query:
            where.append("(t.run_id LIKE %s ESCAPE '!' OR t.design_revision_id LIKE %s ESCAPE '!' "
                         "OR t.flow LIKE %s ESCAPE '!' OR COALESCE(t.platform,'') LIKE %s ESCAPE '!')")
            pattern = _like(query)
            filters.extend((pattern, pattern, pattern, pattern))
        filter_clause = " AND ".join(where)
        filter_params = tuple(filters)
        ordered = list(filters)
        if after_created_at is not None and after_run_id is not None:
            cursor_run_id, separator, cursor_kind = after_run_id.rpartition(":")
            if not separator or not cursor_run_id or cursor_kind not in {"verification", "implementation"}:
                raise InvalidRequestError("Invalid design timeline cursor position")
            moment = after_created_at.astimezone(UTC).replace(tzinfo=None)
            strict = ">" if oldest_first else "<"
            where.append(
                f"(t.created_at{strict}%s OR (t.created_at=%s AND "
                f"(t.run_id{strict}%s OR (t.run_id=%s AND t.run_kind{strict}%s))))"
            )
            ordered.extend((moment, moment, cursor_run_id, cursor_run_id, cursor_kind))
        direction = "ASC" if oldest_first else "DESC"
        clause = " AND ".join(where)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"WITH timeline AS ({union}) SELECT * FROM timeline t WHERE {clause} "
                f"ORDER BY t.created_at {direction},t.run_id {direction},t.run_kind {direction} LIMIT %s",
                (*ordered, limit + 1),
            )
            total_row = self._db.fetch_one(
                conn,
                f"WITH timeline AS ({union}) SELECT COUNT(*) AS total FROM timeline t WHERE {filter_clause}",
                filter_params,
            )
        if total_row is None:
            raise StorageBackendError("Could not count design timeline records", design_id=design_id)
        page = rows[:limit]
        has_more = len(rows) > limit
        last = page[-1] if has_more and page else None
        items = tuple({
            **row,
            "created_at": _aware(row["created_at"]),
            "finished_at": _aware(row["finished_at"]),
            "result_available": bool(row["result_available"]),
        } for row in page)
        return DesignTimelinePage(
            items=items,
            total=int(total_row["total"]),
            has_more=has_more,
            next_created_at=None if last is None else _aware(last["created_at"]),
            next_run_id=None if last is None else f"{last['run_id']}:{last['run_kind']}",
        )


__all__ = ["DesignRunTimelineStore", "DesignTimelinePage"]
