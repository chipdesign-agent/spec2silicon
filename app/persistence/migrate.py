"""显式数据库迁移、MinIO 初始化与旧 SQLite 只读归档入口。

服务启动只校验 schema，不在运行路径里建表或建桶。所有命令只作用于显式选择的
``main`` / ``test`` / ``scratch`` profile；MySQL 与 MinIO 必须解析到同一 profile。

常用命令（仓库根目录）::

    python -m app.persistence.migrate schema-verify --profile main
    python -m app.persistence.migrate schema-apply --profile test
    python -m app.persistence.migrate unified-schema-apply --profile test --confirm-cda-test
    CDA_ALLOW_MAIN_DDL=1 python -m app.persistence.migrate db-init \\
        --profile main --allow-production
    python -m app.persistence.migrate db-reset --profile test
    python -m app.persistence.migrate archive-sqlite runs/v2/api.sqlite3 runs/archive

``db-reset`` 与 ``minio-clear`` 只接受名字含 test/scratch 的目标，main 不提供
force。旧 SQLite 只归档，不导入 MySQL。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, replace
from pathlib import Path

from app.errors import ChipDesignError, ConfigurationError
from app.observability.logging import configure_logging
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings, artifacts_migration
from app.persistence.db_profiles import (
    DatabaseProfile,
    migration_credentials_from_env,
    require_disposable_name,
    require_same_mysql_target,
    resolve_profile,
)
from app.persistence.platform_db import (
    PLATFORM_MIGRATIONS,
    SCHEMA_VERSION,
    PlatformDatabase,
    PlatformSettings,
)
from app.persistence.schema import preview_migrations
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
    dry_run = commands.add_parser("schema-dry-run", help="只读列出迁移/checksum/表存在性，不执行 DDL")
    dry_run.add_argument("--profile", required=True, choices=_PROFILE_CHOICES)

    unified_schema = commands.add_parser(
        "unified-schema-apply",
        help="仅对精确 cda_test 应用统一 schema，不导入历史或启用统一运行时",
    )
    unified_schema.add_argument("--profile", required=True, choices=("test",))
    unified_schema.add_argument(
        "--confirm-cda-test",
        action="store_true",
        required=True,
        help="确认目标是实时 test 历史库 cda_test，且已备份",
    )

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

    inventory = commands.add_parser("unified-backup", help="只读备份开发执行库存和索引对象")
    inventory.add_argument("--profile", required=True, choices=("test", "scratch"))
    inventory.add_argument("output", type=Path, help="尚不存在的备份目录")

    inventory_verify = commands.add_parser("unified-verify", help="离线验证库存备份")
    inventory_verify.add_argument("archive", type=Path)
    inventory_verify.add_argument("--manifest-sha256", required=True)

    for name, description in (
        ("unified-restore", "校验并回放到专用离线 scratch"),
        ("unified-prepare", "对账已恢复的离线 scratch 并准备统一账本"),
    ):
        target = commands.add_parser(name, help=description)
        target.add_argument("--profile", required=True, choices=("scratch",))
        target.add_argument("--offline-target", action="store_true", required=True,
                            help="确认目标已初始化，且没有运行中的服务或其他写入者")
        target.add_argument("archive", type=Path)
        target.add_argument("--manifest-sha256", required=True)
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


def _schema_dry_run(profile: DatabaseProfile | str) -> int:
    selected, platform_settings, artifact_settings = _database_settings(profile)
    database = PlatformDatabase(platform_settings)
    # 使用运行账号，不加载迁移凭据，不构造 MinIO 客户端。
    with database.connection() as conn:
        preview = preview_migrations(
            conn, PLATFORM_MIGRATIONS, recognized=(artifacts_migration(artifact_settings.table),),
        )
    print(json.dumps({
        **asdict(preview), "consistent": preview.consistent, "profile": selected.value,
        "database": platform_settings.database,
        "notice": "只读库存不授予迁移权限；列、索引与 DDL 恢复仍需逐步预检",
    }, ensure_ascii=False, sort_keys=True))
    return 0 if preview.consistent else 2


def _unified_schema_apply(profile: DatabaseProfile | str | None, confirm: bool) -> int:
    selected, platform_settings, _artifact_settings = _database_settings(
        profile, migration=True
    )
    if selected is not DatabaseProfile.TEST or platform_settings.database != "cda_test":
        raise ConfigurationError("统一 schema 实时迁移只允许精确的 test/cda_test 目标")
    if not confirm:
        raise ConfigurationError("必须显式确认已备份的 cda_test 目标")
    database = PlatformDatabase(platform_settings)
    performed = database.apply_unified_schema(allow_test=True)
    # 授权已在上一行用完；ensure 是只读复核，没有也不需要授权开关。
    database.ensure_unified_schema()
    print(
        f"unified-schema-apply 完成：profile={selected.value} "
        f"database={platform_settings.database} "
        f"migrations={','.join(performed) or 'none'}"
    )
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


def _unified_inventory(args: argparse.Namespace) -> int:
    from app.persistence.unified_backup import backup, restore_backup, verify_backup

    if args.command == "unified-verify":
        summary = verify_backup(args.archive, args.manifest_sha256)
    else:
        selected, platform, artifacts = _database_settings(
            args.profile, migration=args.command == "unified-prepare",
        )
        _, minio = _minio_settings(selected)
        db = PlatformDatabase(platform)
        index = MySQLArtifactIndex(artifacts)
        remote = MinioArtifactBackend(minio)
        if args.command == "unified-prepare":
            from tempfile import TemporaryDirectory

            from app.persistence.unified_backfill import prepare_unified_inventory
            from app.persistence.unified_backup import _validate_target
            from app.storage.artifact_store import ArtifactStore

            _validate_target(db, index, remote, restore=True)
            scratch = REPO_ROOT / "scratch"
            scratch.mkdir(exist_ok=True)
            with TemporaryDirectory(prefix="unified-cache-", dir=scratch) as cache:
                performed = prepare_unified_inventory(
                    db, index, remote, args.archive, args.manifest_sha256,
                    artifacts=ArtifactStore(cache, index=index, backend=remote),
                )
            print(f"unified-prepare 通过：migrations={','.join(performed) or 'none'} "
                  f"inventory_sha256={args.manifest_sha256}")
            return 0
        if args.command == "unified-backup":
            try:
                summary = backup(db, index, remote, args.output)
            except OSError as exc:
                raise ConfigurationError("无法写入全新的备份目录，请检查路径与权限") from exc
        else:
            summary = restore_backup(db, index, remote, args.archive, args.manifest_sha256)
    print(f"{args.command} 通过：tables={len(summary.counts)} rows={sum(summary.counts.values())} "
          f"objects={summary.object_count} manifest_sha256={summary.manifest_sha256}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "unified-verify":
        return _unified_inventory(args)
    configure_logging()
    env_path = env_file_path(REPO_ROOT / ENV_FILE_NAME)
    loaded = load_env_file(env_path) if env_path is not None else []
    if loaded:
        print(f"已从 .env 读取：{', '.join(loaded)}（值不回显）", file=sys.stderr)

    if args.command in {"unified-backup", "unified-restore", "unified-prepare"}:
        return _unified_inventory(args)
    if args.command == "schema-apply":
        return _schema_apply(args.profile, args.allow_production)
    if args.command == "schema-verify":
        return _schema_verify(args.profile)
    if args.command == "schema-dry-run":
        return _schema_dry_run(args.profile)
    if args.command == "unified-schema-apply":
        return _unified_schema_apply(args.profile, args.confirm_cda_test)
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
