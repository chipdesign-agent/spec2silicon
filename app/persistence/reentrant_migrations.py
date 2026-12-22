"""MySQL 隐式 DDL 提交下的逐语句恢复；仅处理带完整布局的新追加迁移。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pymysql

from app.errors import ConfigurationError
from app.persistence.asset_schema import STEP_LAYOUT
from app.persistence.table_layout import TableLayout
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


def _steps(conn: pymysql.connections.Connection, step_layout: TableLayout = STEP_LAYOUT) -> dict[tuple[str, int], dict[str, Any]]:
    if not step_layout.verify(conn):
        return {}
    with conn.cursor() as cursor:
        cursor.execute("SELECT migration,ordinal,migration_checksum,statement_checksum,state "
                       f"FROM `{step_layout.name}`")
        return {(row["migration"], int(row["ordinal"])): row for row in cursor.fetchall()}


def _preflight(conn: pymysql.connections.Connection, migrations: Sequence[Migration], *,
               step_layout: TableLayout = STEP_LAYOUT, recognized: Sequence[Migration] = ()) -> dict[str, str]:
    names = [migration.name for migration in migrations]
    if len(set(names)) != len(names):
        raise ConfigurationError("迁移名重复")
    checked = [migration for migration in migrations if migration.layouts]
    first_checked = next(index for index, migration in enumerate(migrations) if migration.layouts)
    if any(not migration.layouts for migration in migrations[first_checked:]):
        raise ConfigurationError("声明式迁移之后不允许追加未核验的 DDL")
    if not checked or checked[0].layouts[0] != step_layout:
        raise ConfigurationError("声明式迁移必须包含固定的步骤检查点布局")
    applied = applied_migrations(conn) if MIGRATIONS_TABLE in table_names(conn) else {}
    known = {migration.name: migration for migration in (*migrations, *recognized)}
    if any(name.startswith("unified_") and name not in known for name in applied):
        raise ConfigurationError("存在本版本未知的统一迁移，拒绝写入")
    steps = _steps(conn, step_layout)
    for name, checksum in applied.items():
        if name in known and known[name].checksum != checksum:
            raise ConfigurationError("已知迁移 checksum 不匹配", migration=name)
    gap = False
    for migration in migrations:
        if migration.name not in applied:
            gap = True
        elif gap or applied[migration.name] != migration.checksum:
            raise ConfigurationError("迁移顺序或 checksum 不匹配", migration=migration.name)
        for ordinal, layout in enumerate(migration.layouts):
            if migration.name not in applied and migration.preconditions:
                precondition = migration.preconditions[ordinal]
                try:
                    if precondition.verify(conn):
                        continue
                except ConfigurationError:
                    pass
                try:
                    target_present = layout.verify(conn)
                except ConfigurationError:
                    target_present = False
                step = steps.get((migration.name, ordinal))
                if (target_present and step is not None and step["state"] == "started"
                        and step["migration_checksum"] == migration.checksum
                        and step["statement_checksum"] == checksum_of((migration.statements[ordinal],))):
                    continue
                raise ConfigurationError(
                    "待执行迁移既不匹配前置布局，也没有可恢复的步骤记录",
                    migration=migration.name, table=layout.name,
                )
            present = layout.verify(conn)
            if migration.name in applied and not present:
                raise ConfigurationError("已完成迁移的表缺失", table=layout.name)
    steps = _steps(conn, step_layout)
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
    conn: pymysql.connections.Connection, migrations: Sequence[Migration], *,
    step_layout: TableLayout = STEP_LAYOUT, recognized: Sequence[Migration] = (),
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
        applied = _preflight(conn, migrations, step_layout=step_layout, recognized=recognized)
        legacy = tuple(m for m in migrations if not m.layouts)
        performed = list(apply_migrations(conn, legacy))
        # 检查点自身是唯一引导例外；重入前仍检查完整布局，不接受同名错误表。
        if not step_layout.verify(conn):
            _execute(conn, step_layout.ddl)
            if not step_layout.verify(conn):
                raise ConfigurationError("步骤表创建后不可见")
        for migration in migrations:
            if not migration.layouts or migration.name in applied:
                continue
            for ordinal, layout in enumerate(migration.layouts):
                statement = migration.statements[ordinal]
                params = (migration.name, ordinal, migration.checksum, checksum_of((statement,)))
                _execute(
                    conn, f"INSERT INTO `{step_layout.name}` "
                    "(migration,ordinal,migration_checksum,statement_checksum,state,updated_at) "
                    "VALUES (%s,%s,%s,%s,'started',%s) "
                    "ON DUPLICATE KEY UPDATE updated_at=VALUES(updated_at)",
                    (*params, datetime.now(UTC).replace(tzinfo=None)),
                )
                try:
                    target_present = layout.verify(conn)
                except ConfigurationError:
                    if not migration.preconditions:
                        raise
                    migration.preconditions[ordinal].verify(conn)
                    target_present = False
                if not target_present:
                    _execute(conn, statement)
                if not layout.verify(conn):
                    raise ConfigurationError("DDL 后置核验失败", table=layout.name)
                _execute(conn, f"UPDATE `{step_layout.name}` SET state='verified',updated_at=%s "
                         "WHERE migration=%s AND ordinal=%s",
                         (datetime.now(UTC).replace(tzinfo=None), migration.name, ordinal))
            _execute(conn, f"INSERT INTO `{MIGRATIONS_TABLE}` (migration,checksum,applied_at) VALUES (%s,%s,%s)",
                     (migration.name, migration.checksum, datetime.now(UTC).replace(tzinfo=None)))
            performed.append(migration.name)
        return tuple(performed)
    finally:
        _execute(conn, "SELECT RELEASE_LOCK(%s)", (lock,))
