"""显式 schema 迁移清单、checksum 与只读校验（阶段 4）。

阶段 4 起 schema 不再在服务启动时隐式创建：

* 建表与写迁移标记**只**发生在迁移命令里（``python -m app.persistence.migrate
  schema-apply``）；应用启动只做只读校验；
* 每个迁移的 checksum 是 DDL 文本的 sha256（只折叠空白，不改语义），落在
  ``platform_schema_migrations``；历史迁移的 DDL 被改动时拒绝继续，而不是静默重放；
* 校验失败一律 ``ConfigurationError``，并给出"先执行迁移"的下一步，不自动修复。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import pymysql

from app.errors import ConfigurationError

#: 迁移标记表：所有 profile 共用同一张表，迁移名全局唯一。
MIGRATIONS_TABLE = "platform_schema_migrations"

MIGRATIONS_TABLE_DDL = f"""
CREATE TABLE IF NOT EXISTS `{MIGRATIONS_TABLE}` (
    migration  VARCHAR(64) NOT NULL,
    checksum   CHAR(64) NOT NULL,
    applied_at DATETIME(6) NOT NULL,
    PRIMARY KEY (migration)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
"""

#: 失败时给出的下一步命令（部署文档与 runbook 使用同一句）。
MIGRATION_HINT = "python -m app.persistence.migrate schema-apply"

_TABLE_PATTERN = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?([A-Za-z0-9_]+)`?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Migration:
    """一次可重复执行（幂等）的 DDL 变更单元。"""

    name: str
    statements: tuple[str, ...]

    @property
    def checksum(self) -> str:
        return checksum_of(self.statements)

    @property
    def tables(self) -> tuple[str, ...]:
        """迁移声明的表名，按出现顺序去重；用于启动时的存在性校验。"""

        found: list[str] = []
        for statement in self.statements:
            for table in _TABLE_PATTERN.findall(statement):
                if table not in found:
                    found.append(table)
        return tuple(found)


def checksum_of(statements: Iterable[str]) -> str:
    """DDL 文本的 sha256；折叠空白，避免纯排版调整改写历史。"""

    digest = hashlib.sha256()
    for statement in statements:
        digest.update(" ".join(statement.split()).encode())
        digest.update(b";")
    return digest.hexdigest()


def table_names(conn: pymysql.connections.Connection) -> set[str]:
    """当前库的表名集合；``SHOW TABLES`` 的列名不固定，取第一列。"""

    with conn.cursor() as cursor:
        cursor.execute("SHOW TABLES")
        return {str(next(iter(row.values()))) for row in cursor.fetchall()}


def applied_migrations(
    conn: pymysql.connections.Connection, *, table: str = MIGRATIONS_TABLE
) -> dict[str, str]:
    """读取已应用迁移；标记表缺失即视为"尚未迁移"。"""

    if table not in table_names(conn):
        raise ConfigurationError(
            f"缺少迁移标记表 {table}：库尚未初始化，请先执行迁移",
            hint=MIGRATION_HINT,
        )
    with conn.cursor() as cursor:
        cursor.execute(f"SELECT migration, checksum FROM `{table}`")
        return {str(row["migration"]): str(row["checksum"]) for row in cursor.fetchall()}


def verify_migrations(
    conn: pymysql.connections.Connection,
    migrations: Sequence[Migration],
    *,
    scope: str,
) -> dict[str, str]:
    """只读校验：迁移标记齐全且 checksum 一致、声明的表都存在。

    不建表、不改列、不补标记：任何不符都让调用方 fail-closed。
    """

    applied = applied_migrations(conn)
    missing: list[str] = []
    mismatched: list[dict[str, str]] = []
    for migration in migrations:
        stored = applied.get(migration.name)
        if stored is None:
            missing.append(migration.name)
        elif stored != migration.checksum:
            mismatched.append(
                {
                    "migration": migration.name,
                    "stored": stored,
                    "expected": migration.checksum,
                }
            )
    tables = table_names(conn)
    missing_tables = [
        table
        for migration in migrations
        for table in migration.tables
        if table not in tables
    ]
    if missing or mismatched or missing_tables:
        raise ConfigurationError(
            f"{scope} schema 未就绪：请先执行迁移，启动路径不做隐式建表",
            hint=MIGRATION_HINT,
            missing_migrations=missing,
            mismatched_migrations=mismatched,
            missing_tables=sorted(set(missing_tables)),
        )
    return applied


def apply_migrations(
    conn: pymysql.connections.Connection, migrations: Sequence[Migration]
) -> tuple[str, ...]:
    """执行缺失的迁移并写标记；已应用且 checksum 一致时跳过（幂等）。

    checksum 变化表示历史迁移被改动：拒绝继续，避免"重放一半"的半迁移库。
    """

    existing_tables = table_names(conn)
    applied = (
        applied_migrations(conn)
        if MIGRATIONS_TABLE in existing_tables
        else {}
    )
    # 先校验整份清单，再执行任何 DDL；避免前面的迁移已落地、后面的 checksum 才报错。
    for migration in migrations:
        stored = applied.get(migration.name)
        if stored is not None and stored != migration.checksum:
            raise ConfigurationError(
                "迁移 checksum 与库内记录不一致，拒绝重放已应用的迁移",
                migration=migration.name,
                stored=stored,
                expected=migration.checksum,
            )
    if MIGRATIONS_TABLE not in existing_tables:
        with conn.cursor() as cursor:
            cursor.execute(MIGRATIONS_TABLE_DDL)
    performed: list[str] = []
    for migration in migrations:
        stored = applied.get(migration.name)
        if stored is not None:
            if stored != migration.checksum:
                raise ConfigurationError(
                    "迁移 checksum 与库内记录不一致，拒绝重放已应用的迁移",
                    migration=migration.name,
                    stored=stored,
                    expected=migration.checksum,
                )
            continue
        for statement in migration.statements:
            with conn.cursor() as cursor:
                cursor.execute(statement)
        with conn.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO `{MIGRATIONS_TABLE}` (migration, checksum, applied_at)"
                " VALUES (%s, %s, %s)",
                (
                    migration.name,
                    migration.checksum,
                    datetime.now(UTC).replace(tzinfo=None),
                ),
            )
        performed.append(migration.name)
    return tuple(performed)


__all__ = [
    "MIGRATION_HINT",
    "MIGRATIONS_TABLE",
    "MIGRATIONS_TABLE_DDL",
    "Migration",
    "applied_migrations",
    "apply_migrations",
    "checksum_of",
    "table_names",
    "verify_migrations",
]
