"""test profile 存储 helper 的纯逻辑守卫测试（不连接 MySQL/MinIO）。"""

from __future__ import annotations

import pytest

from tests.support.infra_fault import InfrastructureFault
from tests.support.mysql_env import settings_from_test_env


def _env() -> dict[str, str]:
    return {
        "CDA_STORAGE_BACKEND": "minio+mysql",
        "CDA_MYSQL_PROFILE": "main",
        "CDA_MYSQL_HOST": "main.example",
        "CDA_MYSQL_USER": "main-user",
        "CDA_MYSQL_PASSWORD": "main-secret",
        "CDA_MYSQL_DATABASE": "cda_main",
        "CDA_MYSQL_TEST_HOST": "mysql.example",
        "CDA_MYSQL_TEST_PORT": "3306",
        "CDA_MYSQL_TEST_USER": "test-user",
        "CDA_MYSQL_TEST_PASSWORD": "test-secret",
        "CDA_MYSQL_TEST_DATABASE": "cda_test",
        "CDA_MINIO_ENDPOINT": "minio.example:9000",
        "CDA_MINIO_ACCESS_KEY": "test-access",
        "CDA_MINIO_SECRET_KEY": "test-secret-key",
        "CDA_MINIO_BUCKET": "cda-artifacts-main",
        "CDA_MINIO_TEST_BUCKET": "cda-artifacts-test",
    }


def test_helper_forces_test_profile_and_never_uses_main_credentials() -> None:
    config = settings_from_test_env(_env())

    assert config.storage.mysql is not None
    assert config.storage.mysql.profile.value == "test"
    assert config.storage.mysql.host == "mysql.example"
    assert config.storage.mysql.database == "cda_test"
    assert config.storage.minio is not None
    assert config.storage.minio.profile.value == "test"
    assert config.storage.minio.bucket == "cda-artifacts-test"
    assert config.platform.profile.value == "test"


def test_helper_rejects_missing_test_credentials_even_when_main_exists() -> None:
    env = _env()
    for suffix in ("HOST", "PORT", "USER", "PASSWORD", "DATABASE"):
        env.pop(f"CDA_MYSQL_TEST_{suffix}")

    with pytest.raises(InfrastructureFault, match="test profile 配置不完整"):
        settings_from_test_env(env)


def test_helper_rejects_non_test_database_and_bucket_names() -> None:
    env = _env()
    env["CDA_MYSQL_TEST_DATABASE"] = "cda_main"
    with pytest.raises(InfrastructureFault, match="名称守卫失败"):
        settings_from_test_env(env)

    env = _env()
    env["CDA_MINIO_TEST_BUCKET"] = "cda-artifacts-main"
    with pytest.raises(InfrastructureFault, match="名称守卫失败"):
        settings_from_test_env(env)
