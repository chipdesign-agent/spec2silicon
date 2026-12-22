"""MySQL profile 隔离、迁移账号与破坏性操作守卫的纯逻辑测试。"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from unittest.mock import MagicMock

import pytest

from app.errors import ConfigurationError
from app.persistence import platform_db
from app.persistence.db_profiles import (
    DatabaseProfile,
    credentials_from_env,
    migration_credentials_from_env,
    require_disposable,
    require_disposable_name,
    require_same_mysql_target,
    require_unified_schema_target,
    require_unified_scratch_name,
)
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.schema import MIGRATIONS_TABLE


@dataclass(frozen=True)
class _Target:
    profile: DatabaseProfile
    host: str
    port: int
    database: str


def _env(profile: DatabaseProfile) -> dict[str, str]:
    prefix = f"CDA_MYSQL_{profile.value.upper()}"
    return {
        f"{prefix}_HOST": "127.0.0.1",
        f"{prefix}_PORT": "3306",
        f"{prefix}_USER": f"cda_{profile.value}",
        f"{prefix}_PASSWORD": f"secret-{profile.value}",
        f"{prefix}_DATABASE": f"cda_{profile.value}",
    }


def test_test_and_scratch_never_fall_back_to_main_credentials() -> None:
    env = {
        "CDA_MYSQL_HOST": "main.example",
        "CDA_MYSQL_USER": "main-user",
        "CDA_MYSQL_PASSWORD": "main-secret",
        "CDA_MYSQL_DATABASE": "cda_main",
    }

    assert credentials_from_env(env).database == "cda_main"
    assert credentials_from_env(env, profile="test") is None
    assert credentials_from_env(env, profile="scratch") is None


def test_main_migration_credentials_are_separate_from_runtime_credentials() -> None:
    env = {
        **_env(DatabaseProfile.MAIN),
        "CDA_MYSQL_MAIN_MIGRATION_USER": "cda_main_migrator",
        "CDA_MYSQL_MAIN_MIGRATION_PASSWORD": "migration-secret",
    }

    runtime = credentials_from_env(env, profile="main")
    migration = migration_credentials_from_env(env, profile="main")

    assert runtime is not None and migration is not None
    assert runtime.user == "cda_main"
    assert migration.user == "cda_main_migrator"
    assert migration.database == runtime.database
    assert migration.host == runtime.host
    assert migration.port == runtime.port


def test_partial_migration_credentials_are_rejected() -> None:
    env = {**_env(DatabaseProfile.MAIN), "CDA_MYSQL_MAIN_MIGRATION_USER": "migrator"}
    with pytest.raises(ConfigurationError, match="必须同时提供"):
        migration_credentials_from_env(env, profile="main")


def test_same_mysql_target_normalizes_host_but_not_database() -> None:
    platform = _Target(DatabaseProfile.TEST, " MySQL.EXAMPLE ", 3306, "cda_test")
    artifacts = _Target(DatabaseProfile.TEST, "mysql.example", 3306, "cda_test")

    require_same_mysql_target(platform, artifacts, mode="test")

    with pytest.raises(ConfigurationError, match="同一 MySQL"):
        require_same_mysql_target(
            platform,
            _Target(DatabaseProfile.TEST, "mysql.example", 3306, "cda_test_other"),
            mode="test",
        )


@pytest.mark.parametrize(
    ("profile", "host", "port", "database"),
    [
        (DatabaseProfile.SCRATCH, "mysql.example", 3306, "cda_test"),
        (DatabaseProfile.TEST, "other.example", 3306, "cda_test"),
        (DatabaseProfile.TEST, "mysql.example", 3307, "cda_test"),
    ],
)
def test_same_mysql_target_rejects_profile_host_port_and_database_drift(
    profile: DatabaseProfile, host: str, port: int, database: str
) -> None:
    platform = _Target(DatabaseProfile.TEST, "mysql.example", 3306, "cda_test")
    with pytest.raises(ConfigurationError):
        require_same_mysql_target(
            platform, _Target(profile, host, port, database), mode="test"
        )


@pytest.mark.parametrize(
    ("profile", "valid", "invalid"),
    [
        (DatabaseProfile.TEST, "cda_test", "cda_prod"),
        (DatabaseProfile.SCRATCH, "cda_scratch", "cda_prod"),
    ],
)
def test_disposable_name_guard_requires_profile_marker(
    profile: DatabaseProfile, valid: str, invalid: str
) -> None:
    require_disposable_name(valid, profile=profile)
    with pytest.raises(ConfigurationError, match="拒绝清空/重置"):
        require_disposable_name(invalid, profile=profile)


def test_main_reset_and_clear_have_no_force_path() -> None:
    with pytest.raises(ConfigurationError, match="不提供 force"):
        require_disposable_name("cda_main", profile="main")
    with pytest.raises(ConfigurationError, match="不提供 force"):
        require_disposable("cda_main", profile="main", allow_production=True, env={})


def test_production_schema_migration_requires_explicit_environment_switch() -> None:
    with pytest.raises(ConfigurationError, match="CDA_ALLOW_MAIN_DDL=1"):
        require_disposable(
            "cda_main", profile="main", allow_production=True, env={}
        )
    require_disposable(
        "cda_main",
        profile="main",
        allow_production=True,
        env={"CDA_ALLOW_MAIN_DDL": "1"},
    )


def test_unified_scratch_name_guard_remains_scratch_only() -> None:
    assert require_unified_scratch_name(
        "cda_unified_scratch_0123456789ab", profile=DatabaseProfile.SCRATCH
    ) == "0123456789ab"
    with pytest.raises(ConfigurationError, match="专用 scratch"):
        require_unified_scratch_name("cda_test", profile=DatabaseProfile.TEST)


@pytest.mark.parametrize(
    ("profile", "database", "allow_test"),
    [
        (DatabaseProfile.SCRATCH, "cda_unified_scratch_0123456789ab", False),
        (DatabaseProfile.TEST, "cda_test", True),
    ],
)
def test_unified_schema_target_allows_only_explicit_safe_targets(
    profile: DatabaseProfile, database: str, allow_test: bool
) -> None:
    require_unified_schema_target(database, profile=profile, allow_test=allow_test)


@pytest.mark.parametrize(
    ("profile", "database", "allow_test"),
    [
        (DatabaseProfile.TEST, "cda_test", False),
        (DatabaseProfile.TEST, "cda_test_other", True),
        (DatabaseProfile.TEST, "CDA_TEST", True),
        (DatabaseProfile.MAIN, "cda_test", True),
        (DatabaseProfile.MAIN, "cda_main", True),
        (DatabaseProfile.SCRATCH, "cda_test", True),
    ],
)
def test_unified_schema_target_rejects_unsafe_or_implicit_targets(
    profile: DatabaseProfile, database: str, allow_test: bool
) -> None:
    with pytest.raises(ConfigurationError, match="只允许"):
        require_unified_schema_target(database, profile=profile, allow_test=allow_test)


def _test_database() -> PlatformDatabase:
    return PlatformDatabase(
        PlatformSettings(
            host="127.0.0.1",
            port=3306,
            user="cda_test",
            password="secret",
            database="cda_test",
            profile=DatabaseProfile.TEST,
        )
    )


def test_unified_schema_apply_rejects_test_without_explicit_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """写侧授权保留：未显式授权的 cda_test 不得被统一迁移改动。"""
    database = _test_database()
    monkeypatch.setattr(
        database,
        "ensure_schema",
        lambda: pytest.fail("未显式授权时不应连接或校验 schema"),
    )
    with pytest.raises(ConfigurationError, match="只允许"):
        database.apply_unified_schema()


def test_unified_schema_readonly_verify_is_decoupled_from_execution_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """锁定 b21c4c8 的意图：只读复核不受执行侧库名门禁约束，且绝不执行 DDL。

    原用例把 read-only 与 apply 两条路径合在一起断言“都必须授权”，解耦提交落地后
    没同步，于是把**正确行为**判成了失败：IDE 数据管理（项目元数据/设计草稿/版本
    账本）在没配执行镜像的部署里会整体 404。现在拆成两半：写侧仍受门禁，读侧必须畅通。
    """
    database = _test_database()
    steps: list[str] = []

    @contextmanager
    def opened(*, autocommit: bool = False):
        assert autocommit is True
        yield MagicMock()

    def fake_verify(_conn, _migrations, *, scope: str = "") -> dict[str, str]:
        steps.append(f"verify:{scope}")
        return {}

    monkeypatch.setattr(database, "ensure_schema", lambda: steps.append("legacy"))
    monkeypatch.setattr(database, "connection", opened)
    monkeypatch.setattr(platform_db, "verify_migrations", fake_verify)
    monkeypatch.setattr(
        platform_db,
        "apply_migrations",
        lambda *_, **__: pytest.fail("只读校验不得执行 DDL"),
    )

    database.ensure_unified_schema()

    assert steps == ["legacy", "verify:统一执行"]


def test_unified_schema_apply_accepts_explicit_cda_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = _test_database()
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = {"acquired": 1}

    @contextmanager
    def opened(*, autocommit: bool = False):
        assert autocommit is True
        yield connection

    monkeypatch.setattr(database, "ensure_schema", lambda: None)
    monkeypatch.setattr(database, "connection", opened)
    monkeypatch.setattr(platform_db, "apply_migrations", lambda *_: ("unified_01",))
    monkeypatch.setattr(platform_db, "verify_migrations", lambda *_, **__: {})

    assert database.apply_unified_schema(allow_test=True) == ("unified_01",)


@pytest.mark.parametrize("marker_only", [False, True])
def test_test_reset_refuses_unified_schema_before_any_drop(
    monkeypatch: pytest.MonkeyPatch, marker_only: bool
) -> None:
    database = _test_database()
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value

    @contextmanager
    def opened(*, autocommit: bool = False):
        assert autocommit is True
        yield connection

    tables = {MIGRATIONS_TABLE} if marker_only else {"platform_unified_runs"}
    monkeypatch.setattr(database, "connection", opened)
    monkeypatch.setattr(platform_db, "table_names", lambda _conn: tables)
    monkeypatch.setattr(
        database,
        "fetch_one",
        lambda *_: {"migration": "unified_01_revision_ledger"},
    )

    with pytest.raises(ConfigurationError, match="不提供重置"):
        database.reset_schema()
    assert not any(
        str(call.args[0]).startswith("DROP TABLE") for call in cursor.execute.call_args_list
    )


def test_test_reset_without_unified_schema_remains_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = _test_database()
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value

    @contextmanager
    def opened(*, autocommit: bool = False):
        yield connection

    monkeypatch.setattr(database, "connection", opened)
    monkeypatch.setattr(platform_db, "table_names", lambda _conn: set())

    database.reset_schema()
    assert any(
        str(call.args[0]).startswith("DROP TABLE") for call in cursor.execute.call_args_list
    )
