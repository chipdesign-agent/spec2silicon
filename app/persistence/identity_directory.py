"""身份结构化记录的事务存储；表名只来自静态白名单。"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from app.errors import ConfigurationError, ConflictError, StorageBackendError
from app.persistence.identity_schema import IDENTITY_LAYOUTS, IDENTITY_MIGRATIONS, IDENTITY_TABLES
from app.persistence.schema import verify_migrations
from app.persistence.platform_db import PlatformDatabase


def encode(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class IdentityTransaction:
    def __init__(self, database: PlatformDatabase, connection: Any) -> None:
        self.database = database
        self.connection = connection

    def member_names(self, subjects: list[str]) -> dict[str, str]:
        names: dict[str, str] = {}
        for start in range(0, len(subjects), 200):
            batch = subjects[start:start + 200]
            placeholders = ",".join(["%s"] * len(batch))
            rows = self.database.fetch_all(
                self.connection,
                f"SELECT document_json,document_checksum FROM `{IDENTITY_TABLES['users']}` "
                f"WHERE record_id IN ({placeholders})", tuple(batch),
            )
            for row in rows:
                user = self._decode(row)
                name = user.get("username") or user.get("display_name")
                if name and user["subject"] in batch:
                    names[user["subject"]] = name
        return names

    def get(self, kind: str, key: str, *, lock: bool = False) -> dict[str, Any] | None:
        table = IDENTITY_TABLES[kind]
        row = self.database.fetch_one(
            self.connection,
            f"SELECT document_json,document_checksum FROM `{table}` WHERE record_id=%s" +
            (" FOR UPDATE" if lock else ""), (key,),
        )
        return None if row is None else self._decode(row)

    @staticmethod
    def _decode(row: dict[str, Any]) -> dict[str, Any]:
        raw = str(row["document_json"])
        if hashlib.sha256(raw.encode()).hexdigest() != row["document_checksum"]:
            raise StorageBackendError("身份记录摘要不匹配")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise StorageBackendError("身份记录结构损坏")
        return value

    def put(self, kind: str, key: str, document: dict[str, Any], *, new: bool = False,
            lookup: str | None = None) -> None:
        if not key or len(key) > 128:
            raise ConfigurationError("身份记录键长度非法")
        if kind in {"events", "versions", "external"} and not new:
            raise ConflictError("身份历史记录不可覆盖")
        table = IDENTITY_TABLES[kind]
        raw = encode(document)
        sql = (f"INSERT INTO `{table}` (record_id,lookup_key,document_json,document_checksum,updated_at) "
               "VALUES (%s,%s,%s,%s,%s)")
        if not new:
            sql += (" ON DUPLICATE KEY UPDATE document_json=VALUES(document_json), "
                    "document_checksum=VALUES(document_checksum),updated_at=VALUES(updated_at)")
        self.database.execute(self.connection, sql,
                              (key, lookup, raw, hashlib.sha256(raw.encode()).hexdigest(),
                               datetime.now(UTC).replace(tzinfo=None)))

    def delete_state(self, kind: str, key: str) -> None:
        if kind not in {"attempts", "limits", "sessions"}:
            raise ConflictError("身份历史与用户目录禁止物理删除")
        self.database.execute(self.connection, f"DELETE FROM `{IDENTITY_TABLES[kind]}` WHERE record_id=%s", (key,))

    def rows(self, kind: str, *, after: str = "", limit: int = 100,
             lookup: str | None = None) -> list[dict[str, Any]]:
        table = IDENTITY_TABLES[kind]
        sql = f"SELECT record_id,document_json,document_checksum FROM `{table}` WHERE record_id>%s"
        params: list[Any] = [after]
        if lookup is not None:
            sql += " AND lookup_key=%s"
            params.append(lookup)
        sql += " ORDER BY record_id LIMIT %s"
        params.append(min(max(limit, 1), 1000))
        return [self._decode(row) for row in self.database.fetch_all(self.connection, sql, params)]


class IdentityRepository:
    """启动时只读检查新表；初始化策略由部署 CLI 显式完成。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self.database = database
        with database.connection(autocommit=True) as conn:
            verify_migrations(conn, IDENTITY_MIGRATIONS, scope="企业身份")
            for layout in IDENTITY_LAYOUTS:
                if not layout.verify(conn):
                    raise ConfigurationError("企业身份 schema 未迁移", table=layout.name)

    @contextmanager
    def transaction(self) -> Iterator[IdentityTransaction]:
        with self.database.transaction() as conn:
            yield IdentityTransaction(self.database, conn)


class MemoryIdentityTransaction:
    """仅供单元测试；同步事务包含回滚，不用于生产。"""

    def __init__(self, records: dict[str, dict[str, Any]]) -> None:
        self.records = records
        self.database = None
        self.connection = None

    def get(self, kind: str, key: str, *, lock: bool = False) -> dict[str, Any] | None:
        return copy.deepcopy(self.records.get(kind, {}).get(key))

    def member_names(self, subjects: list[str]) -> dict[str, str]:
        return {subject: name for subject in subjects if (user := self.get("users", subject))
                and (name := user.get("username") or user.get("display_name"))}

    def put(self, kind: str, key: str, document: dict[str, Any], *, new: bool = False,
            lookup: str | None = None) -> None:
        table = self.records.setdefault(kind, {})
        if (new or kind in {"events", "versions", "external"}) and key in table:
            raise ConflictError("身份记录已存在")
        if kind == "users" and lookup and any(
                value.get("username_key") == lookup for old, value in table.items() if old != key):
            raise ConflictError("用户名已存在")
        table[key] = copy.deepcopy(document)

    def delete_state(self, kind: str, key: str) -> None:
        if kind not in {"attempts", "limits", "sessions"}:
            raise ConflictError("身份历史与用户目录禁止物理删除")
        self.records.get(kind, {}).pop(key, None)

    def rows(self, kind: str, *, after: str = "", limit: int = 100,
             lookup: str | None = None) -> list[dict[str, Any]]:
        return [copy.deepcopy(value) for key, value in sorted(self.records.get(kind, {}).items())
                if key > after and (lookup is None or value.get("username_key") == lookup)][:limit]


class MemoryIdentityRepository:
    def __init__(self) -> None:
        self.database = None
        self.records: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    @contextmanager
    def transaction(self) -> Iterator[MemoryIdentityTransaction]:
        with self._lock:
            snapshot = copy.deepcopy(self.records)
            try:
                yield MemoryIdentityTransaction(self.records)
            except BaseException:
                self.records = snapshot
                raise
