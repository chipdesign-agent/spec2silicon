"""本地开发令牌的 MySQL 存储（阶段 2）。

边界与 :mod:`app.persistence.identity_store` 一致：只保存哈希，明文不落库；
``mark_used`` 用条件更新实现一次性令牌的原子消费，并发重放只有一次成功。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.errors import StorageBackendError
from app.persistence.platform_db import PlatformDatabase
from app.security.local_token import LocalTokenRecord

_COLUMNS = (
    "token_id, subject, label, one_time, created_at, expires_at, used_at, revoked_at"
)


def _naive(value: datetime) -> datetime:
    """MySQL DATETIME 不带时区，统一按 UTC 存取。"""

    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class MySQLLocalTokenStore:
    """``platform_local_tokens`` 表的最小读写面。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def create(self, record: LocalTokenRecord, token_hash: str) -> None:
        sql = """
            INSERT INTO platform_local_tokens
                (token_id, token_hash, subject, label, one_time, created_at, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """
        params = (
            record.token_id,
            token_hash,
            record.subject,
            record.label,
            1 if record.one_time else 0,
            _naive(record.created_at),
            _naive(record.expires_at),
        )
        with self._db.connection() as conn:
            self._db.execute(conn, sql, params)

    def get(self, token_hash: str) -> LocalTokenRecord | None:
        sql = f"SELECT {_COLUMNS} FROM platform_local_tokens WHERE token_hash = %s"
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, (token_hash,))
        if row is None:
            return None
        return _record_from_row(row)

    def mark_used(self, token_id: str, *, now: datetime) -> bool:
        sql = (
            "UPDATE platform_local_tokens SET used_at = %s "
            "WHERE token_id = %s AND used_at IS NULL AND revoked_at IS NULL"
        )
        with self._db.connection() as conn:
            return bool(self._db.execute(conn, sql, (_naive(now), token_id)))

    def revoke(self, token_id: str, *, now: datetime) -> bool:
        sql = (
            "UPDATE platform_local_tokens SET revoked_at = %s "
            "WHERE token_id = %s AND revoked_at IS NULL"
        )
        with self._db.connection() as conn:
            return bool(self._db.execute(conn, sql, (_naive(now), token_id)))

    def usable_count(self, subject: str, *, now: datetime) -> int:
        sql = """
            SELECT COUNT(*) AS total FROM platform_local_tokens
             WHERE subject = %s AND used_at IS NULL AND revoked_at IS NULL
               AND expires_at > %s
        """
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, (subject, _naive(now)))
        return 0 if row is None else int(row["total"])

    def consumed_count(self, subject: str) -> int:
        sql = (
            "SELECT COUNT(*) AS total FROM platform_local_tokens "
            "WHERE subject = %s AND used_at IS NOT NULL"
        )
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, (subject,))
        return 0 if row is None else int(row["total"])


def _record_from_row(row: dict[str, Any]) -> LocalTokenRecord:
    try:
        return LocalTokenRecord(
            token_id=str(row["token_id"]),
            subject=str(row["subject"]),
            label=str(row["label"]),
            one_time=bool(row["one_time"]),
            created_at=_utc(row["created_at"]),
            expires_at=_utc(row["expires_at"]),
            used_at=None if row["used_at"] is None else _utc(row["used_at"]),
            revoked_at=None if row["revoked_at"] is None else _utc(row["revoked_at"]),
        )
    except (ValueError, KeyError) as exc:
        raise StorageBackendError("本地令牌记录损坏", error=str(exc)) from exc


__all__ = ["MySQLLocalTokenStore"]
