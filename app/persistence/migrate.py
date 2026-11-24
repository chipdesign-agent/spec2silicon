"""显式数据库迁移、MinIO 初始化与旧 SQLite 只读归档入口。

服务启动只校验 schema，不在运行路径里建表或建桶。所有命令只作用于显式选择的
``main`` / ``test`` / ``scratch`` profile；MySQL 与 MinIO 必须解析到同一 profile。

常用命令（仓库根目录）::

    python -m app.persistence.migrate schema-verify --profile main
    python -m app.persistence.migrate schema-apply --profile test
    CDA_ALLOW_MAIN_DDL=1 python -m app.persistence.migrate db-init \\
        --profile main --allow-production
    python -m app.persistence.migrate db-reset --profile test
    python -m app.persistence.migrate archive-sqlite runs/v2/api.sqlite3 runs/archive

``db-reset`` 与 ``minio-clear`` 只接受名字含 test/scratch 的目标，main 不提供
force。旧 SQLite 只归档，不导入 MySQL。
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path

from app.errors import ChipDesignError, ConfigurationError
from app.observability.logging import configure_logging
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
from app.persistence.db_profiles import (
    PRODUCTION_DDL_ENV,
    DatabaseProfile,
    migration_credentials_from_env,
    require_disposable_name,
    require_same_mysql_target,
    resolve_profile,
)
from app.persistence.platform_db import (
    SCHEMA_VERSION,
    PlatformDatabase,
    PlatformSettings,
)
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

REPO_ROOT = Path(__file__).resolve().parents[2]
_PROFILE_CHOICES = tuple(profile.value for profile in DatabaseProfile)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ChipDesign Agent 平台存储显式管理入口")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, help_text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument(
            "--profile",
            choices=_PROFILE_CHOICES,
            default=None,
            help="目标 profile；默认读取 CDA_MYSQL_PROFILE，未设置时为 main",
        )
        return sub

    apply = command("schema-apply", "应用缺失的 MySQL schema 迁移")
    apply.add_argument(
        "--allow-production",
        action="store_true",
        help="允许显式迁移 main；仍要求 CDA_ALLOW_MAIN_DDL=1 和迁移专用账号",
    )

    command("schema-verify", "只读校验 MySQL schema 迁移与版本")

    init = command("db-init", "对指定 profile 执行 schema-apply 并幂等创建 MinIO 桶")
    init.add_argument(
        "--allow-production",
        action="store_true",
        help="允许显式初始化 main；仍要求 CDA_ALLOW_MAIN_DDL=1 和迁移专用账号",
    )

    command("db-reset", "重建 test/scratch 的受管表并清空对应 MinIO 桶")
    command("minio-init", "只对指定 profile 幂等创建 MinIO 桶")
    command("minio-clear", "只清空名字含 test/scratch 的 MinIO 桶")

    archive = commands.add_parser("archive-sqlite", help="只读导出旧 SQLite 并校验归档")
    archive.add_argument("source", type=Path, help="旧 SQLite 文件")
    archive.add_argument("output", type=Path, help="尚不存在的归档目录")

    verify = commands.add_parser("archive-verify", help="校验 JSONL、manifest 与源 SQLite")
    verify.add_argument("archive", type=Path, help="归档目录")
    verify.add_argument("--source", type=Path, default=None, help="可选：覆盖源 SQLite 路径")
    return parser


def _database_settings(
    profile: DatabaseProfile | str | None,
    *,
    migration: bool = False,
) -> tuple[DatabaseProfile, PlatformSettings, MySQLSettings]:
    selected = resolve_profile(profile)
    platform = PlatformSettings.from_env(profile=selected)
    artifacts = MySQLSettings.from_env(profile=selected)
    if platform is None or artifacts is None:
        raise ConfigurationError(
            "未配置平台数据库：请设置 CDA_MYSQL_<PROFILE>_HOST/USER/PASSWORD/DATABASE",
            profile=selected.value,
        )
    if platform.profile is not selected or artifacts.profile is not selected:
        raise ConfigurationError("MySQL profile 解析不一致", profile=selected.value)
    require_same_mysql_target(platform, artifacts, mode="存储管理命令")
    if migration:
        credentials = migration_credentials_from_env(profile=selected)
        if credentials is None:
            raise ConfigurationError("未配置迁移数据库凭据", profile=selected.value)
        if selected is DatabaseProfile.MAIN and not os.environ.get(
            "CDA_MYSQL_MAIN_MIGRATION_USER"
        ):
            raise ConfigurationError(
                "main 显式迁移必须配置 CDA_MYSQL_MAIN_MIGRATION_USER/PASSWORD；"
                "运行账号按契约没有 DDL 权限"
            )
        platform = replace(
            platform,
            user=credentials.user,
            password=credentials.password,
        )
        artifacts = replace(
            artifacts,
            user=credentials.user,
            password=credentials.password,
        )
    return selected, platform, artifacts


def _minio_settings(
    profile: DatabaseProfile | str | None,
) -> tuple[DatabaseProfile, MinioSettings]:
    selected = resolve_profile(profile)
    settings = MinioSettings.from_env(profile=selected)
    if settings is None:
        raise ConfigurationError(
            "未配置 MinIO：需要 CDA_MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY",
            profile=selected.value,
        )
    if settings.profile is not selected:
        raise ConfigurationError("MinIO profile 解析不一致", profile=selected.value)
    return selected, settings


def _apply(
    platform: PlatformDatabase,
    artifacts: MySQLArtifactIndex,
    *,
    allow_production: bool,
) -> tuple[str, ...]:
    performed = list(platform.apply_schema(allow_production=allow_production))
    performed.extend(artifacts.apply_schema(allow_production=allow_production))
    platform.ensure_schema()
    artifacts.ensure_schema()
    return tuple(performed)


def _schema_apply(profile: DatabaseProfile | str | None, allow_production: bool) -> int:
    selected, platform_settings, artifact_settings = _database_settings(
        profile, migration=True
    )
    performed = _apply(
        PlatformDatabase(platform_settings),
        MySQLArtifactIndex(artifact_settings),
        allow_production=allow_production,
    )
    print(
        f"schema-apply 完成：profile={selected.value} "
        f"version={SCHEMA_VERSION} migrations={','.join(performed) or 'none'}"
    )
    return 0


def _schema_verify(profile: DatabaseProfile | str | None) -> int:
    selected, platform_settings, artifact_settings = _database_settings(profile)
    PlatformDatabase(platform_settings).ensure_schema()
    MySQLArtifactIndex(artifact_settings).ensure_schema()
    print(f"schema-verify 通过：profile={selected.value} version={SCHEMA_VERSION}")
    return 0


def _db_init(profile: DatabaseProfile | str | None, allow_production: bool) -> int:
    selected, platform_settings, artifact_settings = _database_settings(
        profile, migration=True
    )
    minio_profile, minio_settings = _minio_settings(selected)
    if minio_profile is not selected:
        raise ConfigurationError("db-init 的 MySQL 与 MinIO profile 不一致")
    performed = _apply(
        PlatformDatabase(platform_settings),
        MySQLArtifactIndex(artifact_settings),
        allow_production=allow_production,
    )
    backend = MinioArtifactBackend(minio_settings)
    backend.create_bucket()
    backend.require_bucket()
    print(
        f"db-init 完成：profile={selected.value} "
        f"migrations={','.join(performed) or 'none'} bucket={minio_settings.bucket}"
    )
    return 0


def _db_reset(profile: DatabaseProfile | str | None) -> int:
    selected, platform_settings, artifact_settings = _database_settings(profile)
    minio_profile, minio_settings = _minio_settings(selected)
    if minio_profile is not selected:
        raise ConfigurationError("db-reset 的 MySQL 与 MinIO profile 不一致")
    # 所有破坏性目标先过代码层守卫，再执行任何删除/清空。
    require_disposable_name(
        platform_settings.database, profile=selected, kind="数据库"
    )
    require_disposable_name(
        minio_settings.bucket, profile=selected, kind="MinIO 桶"
    )

    platform = PlatformDatabase(platform_settings)
    artifacts = MySQLArtifactIndex(artifact_settings)
    backend = MinioArtifactBackend(minio_settings)
    platform.reset_schema()
    artifacts.reset_schema()
    backend.create_bucket()
    removed = backend.clear_bucket()
    _apply(platform, artifacts, allow_production=False)
    print(
        f"db-reset 完成：profile={selected.value} "
        f"bucket={minio_settings.bucket} removed_objects={removed}"
    )
    return 0


def _minio_init(profile: DatabaseProfile | str | None) -> int:
    selected, settings = _minio_settings(profile)
    backend = MinioArtifactBackend(settings)
    backend.create_bucket()
    backend.require_bucket()
    print(f"minio-init 完成：profile={selected.value} bucket={settings.bucket}")
    return 0


def _minio_clear(profile: DatabaseProfile | str | None) -> int:
    selected, settings = _minio_settings(profile)
    # 先校验目标名，再构造客户端或发起任何网络请求。
    require_disposable_name(settings.bucket, profile=selected, kind="MinIO 桶")
    backend = MinioArtifactBackend(settings)
    removed = backend.clear_bucket()
    print(
        f"minio-clear 完成：profile={selected.value} "
        f"bucket={settings.bucket} removed_objects={removed}"
    )
    return 0


def _archive_sqlite(source: Path, output: Path) -> int:
    from app.persistence.run_archive import archive_sqlite

    result = archive_sqlite(source, output)
    print(
        f"archive-sqlite 完成：rows={result.row_count} "
        f"archive={result.archive_dir} database_sha256={result.database_sha256}"
    )
    return 0


def _archive_verify(archive: Path, source: Path | None) -> int:
    from app.persistence.run_archive import verify_archive

    result = verify_archive(archive, source=source)
    print(
        f"archive-verify 通过：rows={result.row_count} "
        f"archive={result.archive_dir} database_sha256={result.database_sha256}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    env_path = env_file_path(REPO_ROOT / ENV_FILE_NAME)
    loaded = load_env_file(env_path) if env_path is not None else []
    if loaded:
        print(f"已从 .env 读取：{', '.join(loaded)}（值不回显）", file=sys.stderr)

    args = _parser().parse_args(argv)
    if args.command == "schema-apply":
        return _schema_apply(args.profile, args.allow_production)
    if args.command == "schema-verify":
        return _schema_verify(args.profile)
    if args.command == "db-init":
        return _db_init(args.profile, args.allow_production)
    if args.command == "db-reset":
        return _db_reset(args.profile)
    if args.command == "minio-init":
        return _minio_init(args.profile)
    if args.command == "minio-clear":
        return _minio_clear(args.profile)
    if args.command == "archive-sqlite":
        return _archive_sqlite(args.source, args.output)
    if args.command == "archive-verify":
        return _archive_verify(args.archive, args.source)
    raise ConfigurationError("未知迁移命令", command=args.command)


def cli(argv: list[str] | None = None) -> int:
    try:
        return main(argv)
    except ChipDesignError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
