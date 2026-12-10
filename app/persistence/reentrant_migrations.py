"""MySQL 隐式 DDL 提交下的逐语句恢复；仅处理带完整布局的新追加迁移。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pymysql

from app.errors import ConfigurationError
from app.persistence.asset_schema import STEP_LAYOUT
from app.persistence.schema import (
    MIGRATIONS_TABLE,
    Migration,
    applied_migrations,
    apply_migrations,
    checksum_of,
    table_names,
)


def _execute(conn: pymysql.connections.Connection, sql: str, params: tuple[Any, ...] = ()) -> None:
    with conn.cursor() as cursor:
        cursor.execute(sql, params)


def _steps(conn: pymysql.connections.Connection) -> dict[tuple[str, int], dict[str, Any]]:
    if not STEP_LAYOUT.verify(conn):
        return {}
    with conn.cursor() as cursor:
        cursor.execute("SELECT migration,ordinal,migration_checksum,statement_checksum,state "
                       "FROM platform_schema_steps")
        return {(row["migration"], int(row["ordinal"])): row for row in cursor.fetchall()}


def _preflight(conn: pymysql.connections.Connection, migrations: Sequence[Migration]) -> dict[str, str]:
    names = [migration.name for migration in migrations]
    if len(set(names)) != len(names):
        raise ConfigurationError("迁移名重复")
    checked = [migration for migration in migrations if migration.layouts]
    first_checked = next(index for index, migration in enumerate(migrations) if migration.layouts)
    if any(not migration.layouts for migration in migrations[first_checked:]):
        raise ConfigurationError("声明式迁移之后不允许追加未核验的 DDL")
    if not checked or checked[0].layouts[0] != STEP_LAYOUT:
        raise ConfigurationError("声明式迁移必须包含固定的步骤检查点布局")
    applied = applied_migrations(conn) if MIGRATIONS_TABLE in table_names(conn) else {}
    if any(name.startswith("unified_") and name not in names for name in applied):
        raise ConfigurationError("存在本版本未知的统一迁移，拒绝写入")
    gap = False
    for migration in migrations:
        if migration.name not in applied:
            gap = True
        elif gap or applied[migration.name] != migration.checksum:
            raise ConfigurationError("迁移顺序或 checksum 不匹配", migration=migration.name)
        for layout in migration.layouts:
            present = layout.verify(conn)
            if migration.name in applied and not present:
                raise ConfigurationError("已完成迁移的表缺失", table=layout.name)
    steps = _steps(conn)
    catalogue = {migration.name: migration for migration in checked}
    for (name, ordinal), row in steps.items():
        migration = catalogue.get(name)
        if migration is None or not 0 <= ordinal < len(migration.statements):
            raise ConfigurationError("存在未知迁移步骤")
        if (row["migration_checksum"] != migration.checksum
                or row["statement_checksum"] != checksum_of((migration.statements[ordinal],))
                or row["state"] not in {"started", "verified"}):
            raise ConfigurationError("迁移步骤身份不匹配", migration=name, ordinal=ordinal)
        if row["state"] == "verified" and not migration.layouts[ordinal].verify(conn):
            raise ConfigurationError("已核验步骤的表缺失", migration=name, ordinal=ordinal)
    for migration in checked:
        if migration.name in applied:
            for ordinal in range(len(migration.statements)):
                if steps.get((migration.name, ordinal), {}).get("state") != "verified":
                    raise ConfigurationError("完成标记缺少逐语句证据", migration=migration.name)
    return applied


def apply_checked_migrations(
    conn: pymysql.connections.Connection, migrations: Sequence[Migration],
) -> tuple[str, ...]:
    """全库互斥；重入仅补全形状正确的步骤，不重建缺失的已完成表。

    连接必须 autocommit：started 在 DDL 前落盘，verified 在后核验后落盘；
    宕机位于任意窗口，下一次都先复验真实信息架构。这里不承诺回滚 DDL。
    """
    if not conn.get_autocommit():
        raise ConfigurationError("DDL 迁移必须使用独立 autocommit 连接，不能加入业务事务")
    with conn.cursor() as cursor:
        cursor.execute("SELECT DATABASE() AS db")
        name = cursor.fetchone()["db"]
        if not name:
            raise ConfigurationError("迁移必须显式选择数据库")
        lock = f"unified-ddl:{name}"
        cursor.execute("SELECT GET_LOCK(%s,0) AS acquired", (lock,))
        if cursor.fetchone()["acquired"] != 1:
            raise ConfigurationError("已有统一迁移正在执行")
    try:
        applied = _preflight(conn, migrations)
        legacy = tuple(m for m in migrations if not m.layouts)
        performed = list(apply_migrations(conn, legacy))
        # 检查点自身是唯一引导例外；重入前仍检查完整布局，不接受同名错误表。
        if not STEP_LAYOUT.verify(conn):
            _execute(conn, STEP_LAYOUT.ddl)
            if not STEP_LAYOUT.verify(conn):
                raise ConfigurationError("步骤表创建后不可见")
        for migration in migrations:
            if not migration.layouts or migration.name in applied:
                continue
            for ordinal, layout in enumerate(migration.layouts):
                params = (migration.name, ordinal, migration.checksum, checksum_of((layout.ddl,)))
                _execute(
                    conn, "INSERT INTO platform_schema_steps "
                    "(migration,ordinal,migration_checksum,statement_checksum,state,updated_at) "
                    "VALUES (%s,%s,%s,%s,'started',%s) "
                    "ON DUPLICATE KEY UPDATE updated_at=VALUES(updated_at)",
                    (*params, datetime.now(UTC).replace(tzinfo=None)),
                )
                if not layout.verify(conn):
                    _execute(conn, layout.ddl)
                if not layout.verify(conn):
                    raise ConfigurationError("DDL 后置核验失败", table=layout.name)
                _execute(conn, "UPDATE platform_schema_steps SET state='verified',updated_at=%s "
                         "WHERE migration=%s AND ordinal=%s",
                         (datetime.now(UTC).replace(tzinfo=None), migration.name, ordinal))
            _execute(conn, f"INSERT INTO `{MIGRATIONS_TABLE}` (migration,checksum,applied_at) VALUES (%s,%s,%s)",
                     (migration.name, migration.checksum, datetime.now(UTC).replace(tzinfo=None)))
            performed.append(migration.name)
        return tuple(performed)
    finally:
        _execute(conn, "SELECT RELEASE_LOCK(%s)", (lock,))
