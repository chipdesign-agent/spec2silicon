"""MySQL profile 隔离、迁移账号与破坏性操作守卫的纯逻辑测试。"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from app.errors import ConfigurationError
from app.persistence.db_profiles import (
    DatabaseProfile,
    credentials_from_env,
    migration_credentials_from_env,
    require_disposable,
    require_disposable_name,
    require_same_mysql_target,
)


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
