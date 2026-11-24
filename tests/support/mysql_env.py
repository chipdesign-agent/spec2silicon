"""真实 MySQL/MinIO 集成测试的 test profile 装配。

所有 helper 都只作用于 ``test`` profile：数据库名与桶名必须含 ``test``，不会回退
main 凭据。配置、schema 或服务不可达统一抛 :class:`InfrastructureFault`，由 pytest
收口为退出码 69；任何路径都不使用 ``pytest.skip``。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from app.errors import ChipDesignError, ConfigurationError
from app.persistence.artifact_index import MySQLSettings
from app.persistence.db_profiles import (
    DatabaseProfile,
    require_disposable_name,
    require_same_mysql_target,
)
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.runtime.env import load_env_file
from app.storage.artifact_store import ArtifactStore
from app.storage.factory import MINIO_MYSQL, StorageSettings
from app.storage.minio_backend import MinioSettings
from tests.support.infra_fault import InfrastructureFault

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = REPO_ROOT / "docker" / ".env.storage"


@dataclass(frozen=True)
class TestStorageSettings:
    """已完成 profile 与名称守卫、但尚未建立网络连接的配置。"""

    storage: StorageSettings
    platform: PlatformSettings


@dataclass(frozen=True)
class OpenTestStorage:
    """已完成 MySQL schema 与 MinIO 桶只读检查的真实测试存储。"""

    settings: StorageSettings
    store: ArtifactStore
    platform: PlatformDatabase


def load_test_env(env_file: Path = DEFAULT_ENV_FILE) -> dict[str, str]:
    """读取本机存储环境文件到独立 dict，并强制切换到 test profile。"""

    if not env_file.is_file():
        raise InfrastructureFault(
            f"缺少 {env_file}：先执行 make storage-env，再执行 "
            "make db-init PROFILE=test && make storage-up"
        )
    env: dict[str, str] = {}
    load_env_file(env_file, env=env, override=True)
    env["CDA_MYSQL_PROFILE"] = "test"
    env["CDA_STORAGE_BACKEND"] = MINIO_MYSQL
    return env


def settings_from_test_env(env: Mapping[str, str]) -> TestStorageSettings:
    """解析并校验 test profile；拒绝 main 回退与不安全的库名/桶名。"""

    source = dict(env)
    source["CDA_MYSQL_PROFILE"] = "test"
    source["CDA_STORAGE_BACKEND"] = MINIO_MYSQL
    required = (
        "CDA_MYSQL_TEST_HOST",
        "CDA_MYSQL_TEST_USER",
        "CDA_MYSQL_TEST_DATABASE",
        "CDA_MINIO_ENDPOINT",
        "CDA_MINIO_ACCESS_KEY",
        "CDA_MINIO_SECRET_KEY",
        "CDA_MINIO_TEST_BUCKET",
    )
    missing = [name for name in required if not (source.get(name) or "").strip()]
    if missing:
        raise InfrastructureFault(
            "test profile 配置不完整：缺少 " + ", ".join(missing)
        )
    try:
        platform = PlatformSettings.from_env(source, profile=DatabaseProfile.TEST)
        mysql = MySQLSettings.from_env(source, profile=DatabaseProfile.TEST)
        minio = MinioSettings.from_env(source, profile=DatabaseProfile.TEST)
        storage = StorageSettings.from_env(source)
    except ConfigurationError as exc:
        raise InfrastructureFault(f"test 存储配置无效：{exc.code} {exc.message}") from exc

    if platform is None or mysql is None or minio is None:
        raise InfrastructureFault(
            "test profile 配置不完整：需要 CDA_MYSQL_TEST_* 与 "
            "CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY"
        )
    if storage.mysql is None or storage.minio is None:
        raise InfrastructureFault("test profile 未能装配 minio+mysql")
    if platform.profile is not DatabaseProfile.TEST or mysql.profile is not DatabaseProfile.TEST:
        raise InfrastructureFault("MySQL profile 不是 test，拒绝连接")
    if minio.profile is not DatabaseProfile.TEST or storage.minio.profile is not DatabaseProfile.TEST:
        raise InfrastructureFault("MinIO profile 不是 test，拒绝连接")
    try:
        require_same_mysql_target(platform, mysql, mode="集成测试")
        require_disposable_name(platform.database, profile="test", kind="数据库")
        require_disposable_name(minio.bucket, profile="test", kind="MinIO 桶")
    except ConfigurationError as exc:
        raise InfrastructureFault(f"test 目标名称守卫失败：{exc.message}") from exc
    return TestStorageSettings(storage=storage, platform=platform)


def open_test_storage(
    root: Path | str,
    *,
    env_file: Path = DEFAULT_ENV_FILE,
) -> OpenTestStorage:
    """打开真实 test 存储；MySQL/MinIO/schema 不可用均抛 InfrastructureFault。"""

    config = settings_from_test_env(load_test_env(env_file))
    try:
        store = config.storage.build_store(root)
        platform = PlatformDatabase(config.platform)
        platform.ensure_schema()
        backend = store.backend
        if backend is None:
            raise InfrastructureFault("test profile 未装配 MinIO 后端")
        backend.require_bucket()
    except InfrastructureFault:
        raise
    except (ChipDesignError, OSError, ValueError) as exc:
        message = exc.message if isinstance(exc, ChipDesignError) else str(exc)
        raise InfrastructureFault(f"MySQL/MinIO test 基础设施不可用：{message}") from exc
    return OpenTestStorage(settings=config.storage, store=store, platform=platform)


__all__ = [
    "DEFAULT_ENV_FILE",
    "OpenTestStorage",
    "TestStorageSettings",
    "load_test_env",
    "open_test_storage",
    "settings_from_test_env",
]
