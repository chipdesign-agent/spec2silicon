"""一次性 MySQL 的隐式 DDL 提交、检查点恢复和形状漂移故障注入。"""

from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from app.errors import ConfigurationError
from app.persistence import reentrant_migrations as recovery
from app.persistence.asset_schema import ASSET_MIGRATIONS, DESIGN_METADATA, SOURCE_VERSIONS, STEP_LAYOUT
from app.persistence.debug_execution_schema import DEBUG_EXECUTION_MIGRATIONS
from app.persistence.debug_lineage_schema import DEBUG_LINEAGE_MIGRATIONS
from app.persistence.execution_infra_schema import EXECUTION_INFRA_MIGRATIONS
from app.persistence.execution_schema import EXECUTION_MIGRATIONS
from app.persistence.input_pin_schema import PIN_MIGRATIONS
from app.persistence.orfs_run_schema import ORFS_RUN_MIGRATIONS
from app.persistence.platform_db import PLATFORM_MIGRATIONS, PlatformDatabase
from app.persistence.profiles_schema import PROFILE_MIGRATIONS
from app.persistence.schema import applied_migrations, apply_migrations, table_names, verify_migrations
from app.persistence.unified_schema import UNIFIED_MIGRATIONS
from app.persistence.workflow_schema import WORKFLOW_MIGRATIONS
from tests.support.unified_mysql import isolated_unified_mysql

pytestmark = pytest.mark.storage_docker

#: 逐语句检查点覆盖的声明式尾段：双草稿资产 + P3 工作流/配置 + P4 Run 冻结输入与远程执行
#: + P5 提案/审批/子 Run 谱系 + P6 Debug 执行记录 + 扩展阶段执行基础设施与 ORFS Run。
#: 追加新迁移时必须一并纳入，否则故障注入窗口与步骤计数会漏掉新增表。
CHECKPOINTED = (*ASSET_MIGRATIONS, *WORKFLOW_MIGRATIONS, *PROFILE_MIGRATIONS, *PIN_MIGRATIONS,
                *EXECUTION_MIGRATIONS, *DEBUG_LINEAGE_MIGRATIONS, *DEBUG_EXECUTION_MIGRATIONS,
                *EXECUTION_INFRA_MIGRATIONS, *ORFS_RUN_MIGRATIONS)


def fresh_database(original: PlatformDatabase) -> PlatformDatabase:
    name = f"cda_unified_scratch_{uuid4().hex[:12]}"
    with original.connection(autocommit=True) as conn, conn.cursor() as cursor:
        cursor.execute(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin")
    database = PlatformDatabase(replace(original.settings, database=name))
    database.apply_schema()
    with database.connection(autocommit=True) as conn:
        apply_migrations(conn, PLATFORM_MIGRATIONS[:-len(CHECKPOINTED)])
    return database


def test_ddl_checkpoint_recovery_every_new_statement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with isolated_unified_mysql(tmp_path, unified=False) as fixture:
        # 每条新 DDL 后断开连接：DDL 已提交，但该步骤尚未写 verified。
        # 对步骤表覆盖引导窗口；对其他表覆盖 started -> DDL -> verified 窗口。
        for target in (layout for migration in CHECKPOINTED for layout in migration.layouts):
            database = fresh_database(fixture.database)
            execute = recovery._execute
            interrupted = False

            def crash_after_ddl(conn, sql, params=(), *, execute=execute, target=target):
                nonlocal interrupted
                execute(conn, sql, params)
                if sql == target.ddl and not interrupted:
                    interrupted = True
                    raise RuntimeError("注入：DDL 已提交，进程退出")

            with monkeypatch.context() as patch:
                patch.setattr(recovery, "_execute", crash_after_ddl)
                with pytest.raises(RuntimeError, match="进程退出"):
                    database.apply_unified_schema()
            assert interrupted
            with database.connection(autocommit=True) as conn:
                assert target.verify(conn)
                before = applied_migrations(conn)
                assert len(before) >= len(PLATFORM_MIGRATIONS) - len(CHECKPOINTED)
            performed = database.apply_unified_schema()
            assert performed and performed[-1] == CHECKPOINTED[-1].name
            assert database.apply_unified_schema() == ()
            with database.connection(autocommit=True) as conn:
                verify_migrations(conn, PLATFORM_MIGRATIONS, scope="故障恢复")
                after = applied_migrations(conn)
                assert all(after[name] == digest for name, digest in before.items())
                steps = recovery._steps(conn)
                assert len(steps) == sum(len(m.statements) for m in CHECKPOINTED)
                assert {row["state"] for row in steps.values()} == {"verified"}
                assert conn.open


def test_marker_write_crash_and_global_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with isolated_unified_mysql(tmp_path, unified=False) as fixture:
        database = fixture.database
        execute = recovery._execute
        interrupted = False

        def crash_after_marker(conn, sql, params=()):
            nonlocal interrupted
            execute(conn, sql, params)
            if sql.startswith("INSERT INTO `platform_schema_migrations`") and not interrupted:
                interrupted = True
                raise RuntimeError("注入：完成标记后退出")

        with monkeypatch.context() as patch:
            patch.setattr(recovery, "_execute", crash_after_marker)
            with pytest.raises(RuntimeError, match="完成标记"):
                database.apply_unified_schema()
        assert database.apply_unified_schema() == tuple(m.name for m in CHECKPOINTED[1:])
        with database.connection(autocommit=True) as holder, holder.cursor() as cursor:
            cursor.execute("SELECT GET_LOCK(%s,0)", (f"unified-ddl:{database.settings.database}",))
            with pytest.raises(ConfigurationError, match="正在执行"):
                database.apply_unified_schema()
        assert database.apply_unified_schema() == ()
        with database.connection() as conn, pytest.raises(ConfigurationError, match="autocommit"):
            apply_migrations(conn, PLATFORM_MIGRATIONS)


def test_schema_drift_rejected_before_any_marker_or_ddl(tmp_path: Path) -> None:
    with isolated_unified_mysql(tmp_path) as fixture:
        database = fixture.database
        for sql, undo, section in (
            ("ALTER TABLE platform_design_metadata MODIFY COLUMN category VARCHAR(65) NOT NULL",
             "ALTER TABLE platform_design_metadata MODIFY COLUMN category VARCHAR(64) NOT NULL", "columns"),
            ("ALTER TABLE platform_design_metadata ALTER INDEX asset_design_scope INVISIBLE",
             "ALTER TABLE platform_design_metadata ALTER INDEX asset_design_scope VISIBLE", "indexes"),
            ("ALTER TABLE platform_design_draft_versions DROP FOREIGN KEY asset_source_design",
             "ALTER TABLE platform_design_draft_versions ADD " + SOURCE_VERSIONS.foreign_keys[0].ddl, "foreign_keys"),
        ):
            with database.connection(autocommit=True) as conn:
                before = applied_migrations(conn)
                tables = table_names(conn)
                with conn.cursor() as cursor:
                    cursor.execute(sql)
                try:
                    with pytest.raises(ConfigurationError) as failure:
                        database.apply_unified_schema()
                    assert failure.value.context["section"] == section
                    assert applied_migrations(conn) == before
                    assert table_names(conn) == tables
                    with pytest.raises(ConfigurationError):
                        verify_migrations(conn, PLATFORM_MIGRATIONS, scope="漂移核验")
                finally:
                    with conn.cursor() as cursor:
                        cursor.execute(undo)
        assert database.apply_unified_schema() == ()
        with database.connection(autocommit=True) as conn:
            with conn.cursor() as cursor:
                cursor.execute("UPDATE platform_schema_steps SET statement_checksum=%s "
                               "WHERE migration=%s AND ordinal=1",
                               ("0" * 64, ASSET_MIGRATIONS[0].name))
            with pytest.raises(ConfigurationError, match="步骤身份"):
                database.apply_unified_schema()


def test_partial_wrong_shape_is_not_adopted(tmp_path: Path) -> None:
    with isolated_unified_mysql(tmp_path, unified=False) as fixture:
        database = fresh_database(fixture.database)
        with database.connection(autocommit=True) as conn:
            before = applied_migrations(conn)
            with conn.cursor() as cursor:
                cursor.execute(DESIGN_METADATA.ddl.replace("VARCHAR(2000)", "VARCHAR(1999)"))
            with pytest.raises(ConfigurationError, match="形状"):
                database.apply_unified_schema()
            assert applied_migrations(conn) == before
            assert STEP_LAYOUT.name not in table_names(conn)
            assert all(m.name not in before for m in UNIFIED_MIGRATIONS[-len(CHECKPOINTED):])
