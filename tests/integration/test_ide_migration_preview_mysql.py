"""一次性 MySQL 中用仅 SELECT 账号验收 dry-run，不接触现有环境。"""

from __future__ import annotations

import secrets
from pathlib import Path

import pymysql
import pytest
from pymysql.cursors import DictCursor

from app.persistence.platform_db import PLATFORM_MIGRATIONS
from app.persistence.schema import MIGRATIONS_TABLE, applied_migrations, preview_migrations, table_names
from app.persistence.unified_schema import UNIFIED_MIGRATIONS
from tests.support.unified_mysql import isolated_unified_mysql

pytestmark = pytest.mark.storage_docker


def test_preview_with_read_only_account_before_and_after_migration(tmp_path: Path) -> None:
    with isolated_unified_mysql(tmp_path, unified=False) as world:
        db = world.database
        secret = secrets.token_urlsafe(32)
        with db.connection(autocommit=True) as conn, conn.cursor() as cursor:
            cursor.execute("CREATE USER %s@'%%' IDENTIFIED BY %s", ("ide_readonly", secret))
            cursor.execute(f"GRANT SELECT ON `{db.settings.database}`.* TO %s@'%%'", ("ide_readonly",))
        with pymysql.connect(
            host=db.settings.host, port=db.settings.port, database=db.settings.database,
            user="ide_readonly", password=secret, cursorclass=DictCursor, autocommit=True,
        ) as readonly:
            before_tables, before_markers = table_names(readonly), applied_migrations(readonly)
            preview = preview_migrations(readonly, PLATFORM_MIGRATIONS)
            assert preview.consistent and preview.read_only
            pending = [item.name for item in preview.migrations if item.state == "pending"]
            assert pending == [item.name for item in UNIFIED_MIGRATIONS]
            assert table_names(readonly) == before_tables
            assert applied_migrations(readonly) == before_markers
            # 实际账户不能写入：证明 dry-run 不是借助迁移账号隐式修复。
            with readonly.cursor() as cursor, pytest.raises(pymysql.err.OperationalError) as denied:
                cursor.execute(f"UPDATE `{MIGRATIONS_TABLE}` SET checksum=checksum")
            assert denied.value.args[0] == 1142
            db.apply_unified_schema()
            after = preview_migrations(readonly, PLATFORM_MIGRATIONS)
            assert after.consistent
            assert all(item.state == "applied" for item in after.migrations)
            assert all(applied_migrations(readonly)[name] == digest for name, digest in before_markers.items())
            # 模拟一次未登记完成的新增 DDL；预检不得为其补写标记。
            with db.connection(autocommit=True) as conn, conn.cursor() as cursor:
                cursor.execute("CREATE TABLE platform_ide_partial_probe (id INT PRIMARY KEY)")
            from app.persistence.schema import Migration

            partial = Migration("ide_partial_probe", ("CREATE TABLE platform_ide_partial_probe (id INT PRIMARY KEY)",))
            broken = preview_migrations(readonly, (*PLATFORM_MIGRATIONS, partial))
            assert not broken.consistent and broken.migrations[-1].state == "partial"
            assert partial.name not in applied_migrations(readonly)
