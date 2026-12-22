"""真实统一 Run 事务测试的隔离 MySQL scratch fixture。

每个上下文启动独立 ``mysql:8.4`` 容器与 ``cda_unified_scratch_<12hex>`` 库；
退出时只停止容器，不删除容器、不 drop/reset 数据库。Artifact 字节使用测试临时目录，
因此这里只要求 Docker/MySQL，不要求 MinIO。
"""

from __future__ import annotations

import os
import secrets
import subprocess
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pymysql

from app.design.ledger import LEDGER_CHECKPOINT
from app.errors import ConfigurationError, StorageBackendError
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
from app.persistence.db_profiles import DatabaseProfile, require_unified_scratch_name
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.unified_backup import _TABLES, _encode, _sha
from app.storage.artifact_store import ArtifactStore
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings
from tests.support.infra_fault import InfrastructureFault


@dataclass(frozen=True)
class UnifiedMySQLFixture:
    database: PlatformDatabase
    artifacts: ArtifactStore
    container_name: str


def _docker(*args: str, env: Mapping[str, str] | None = None) -> str:
    command = ["docker", *args]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=None if env is None else dict(env),
            timeout=30,
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as exc:
        raise InfrastructureFault("Docker 不可用，无法执行统一 MySQL 集成测试") from exc
    if completed.returncode != 0:
        raise InfrastructureFault(f"Docker 命令失败：{args[0]}（退出码 {completed.returncode}）")
    return completed.stdout.strip()


def _stop_and_remove(container_name: str) -> None:
    """收尾必须尽力而为：停止失败也要尝试删除，否则容器会永久残留。"""

    for args in (("stop", container_name), ("rm", "-f", "-v", container_name)):
        try:
            _docker(*args)
        except InfrastructureFault:
            continue


def _reap_stale_scratch() -> None:
    """启动前清掉上次中断留下的同前缀已退出容器；不做全局 prune。"""

    try:
        listing = _docker(
            "ps", "-a", "--filter", "name=cda-unified-it-", "--filter", "status=exited", "--quiet"
        )
    except InfrastructureFault:
        return
    for container_id in (line.strip() for line in listing.splitlines()):
        if not container_id:
            continue
        try:
            _docker("rm", "-f", container_id)
        except InfrastructureFault:
            continue


def _wait_for_mysql(settings: dict[str, object]) -> None:
    last: pymysql.MySQLError | None = None
    for _ in range(60):
        try:
            with pymysql.connect(
                host=str(settings["host"]),
                port=int(settings["port"]),
                user=str(settings["user"]),
                password=str(settings["password"]),
                database=str(settings["database"]),
                charset="utf8mb4",
                connect_timeout=1,
                read_timeout=2,
                write_timeout=2,
            ):
                return
        except pymysql.MySQLError as exc:
            last = exc
            time.sleep(1)
    raise InfrastructureFault("隔离 MySQL 容器在 60 秒内未就绪") from last


def seed_empty_ledger_checkpoint(database: PlatformDatabase) -> bool:
    """为本地字节存储的空库存登记 checkpoint；不替代生产回填校验。"""

    with database.connection() as conn:
        for table in _TABLES:
            row = database.fetch_one(conn, f"SELECT COUNT(*) AS count FROM `{table}`")
            if row is None or int(row["count"]) != 0:
                raise ConfigurationError("空账本 checkpoint 只能登记在空旧库存上", table=table)
    inventory = {table: [] for table in sorted(_TABLES)}
    expected = _sha(_encode(inventory))
    with database.transaction() as conn:
        existing = database.fetch_one(
            conn,
            "SELECT inventory_sha256 FROM platform_unified_checkpoints WHERE checkpoint=%s",
            (LEDGER_CHECKPOINT,),
        )
        if existing is not None:
            if existing["inventory_sha256"] != expected:
                raise ConfigurationError("空账本 checkpoint 已绑定其他库存摘要")
            return False
        database.execute(
            conn,
            "INSERT INTO platform_unified_checkpoints "
            "(checkpoint,inventory_sha256,completed_at) VALUES (%s,%s,%s)",
            (LEDGER_CHECKPOINT, expected, datetime.now(UTC).replace(tzinfo=None)),
        )
    return True


@contextmanager
def isolated_unified_mysql(
    root: Path,
    *,
    unified: bool = True,
    ready_ledger: bool = False,
) -> Iterator[UnifiedMySQLFixture]:
    """启动一次性 scratch；``unified=False`` 用于验证未迁移启动 fail-closed。"""

    suffix = uuid4().hex[:12]
    container_name = f"cda-unified-it-{suffix}"
    database_name = f"cda_unified_scratch_{suffix}"
    password = secrets.token_urlsafe(30)
    env = {**os.environ, "MYSQL_ROOT_PASSWORD": password}
    _reap_stale_scratch()
    _docker(
        "run",
        "--pull=never",
        "--detach",
        "--name",
        container_name,
        "-p",
        "127.0.0.1::3306",
        "-e",
        "MYSQL_ROOT_PASSWORD",
        "-e",
        "MYSQL_ROOT_HOST=%",
        "-e",
        f"MYSQL_DATABASE={database_name}",
        "mysql:8.4",
        env=env,
    )
    try:
        port_text = _docker("port", container_name, "3306/tcp")
        try:
            port = int(port_text.rsplit(":", 1)[1])
        except (IndexError, ValueError) as exc:
            raise InfrastructureFault("无法解析隔离 MySQL 容器端口") from exc
        connection = {
            "host": "127.0.0.1",
            "port": port,
            "user": "root",
            "password": password,
            "database": database_name,
        }
        _wait_for_mysql(connection)
        settings = PlatformSettings(
            **connection,
            profile=DatabaseProfile.SCRATCH,
        )
        database = PlatformDatabase(settings)
        try:
            database.apply_schema()
            if unified:
                # The remote publication ALTER preflight requires the original
                # publication table, even on a brand-new scratch database.
                from app.persistence.schema import apply_migrations
                from app.persistence.unified_schema import UNIFIED_MIGRATIONS

                publication = next(i for i, step in enumerate(UNIFIED_MIGRATIONS)
                                   if step.name == "unified_06_stage_publication")
                with database.connection(autocommit=True) as conn:
                    apply_migrations(conn, UNIFIED_MIGRATIONS[:publication + 1])
                database.apply_unified_schema()
                if ready_ledger:
                    seed_empty_ledger_checkpoint(database)
            artifacts = ArtifactStore(root / "artifacts")
        except StorageBackendError as exc:
            raise InfrastructureFault(f"隔离 MySQL/schema 不可用：{exc.message}") from exc
        yield UnifiedMySQLFixture(database=database, artifacts=artifacts, container_name=container_name)
    finally:
        _stop_and_remove(container_name)


@contextmanager
def isolated_unified_storage(root: Path, *, ready_ledger: bool = False) -> Iterator[UnifiedMySQLFixture]:
    """两个一次性容器，凭据仅随机生成；不读取本机存储环境文件。"""
    with isolated_unified_mysql(root, ready_ledger=ready_ledger) as fixture:
        suffix = require_unified_scratch_name(fixture.database.settings.database, profile=DatabaseProfile.SCRATCH)
        container = f"cda-asset-it-minio-{suffix}"
        user, secret = f"scratch-{suffix}", secrets.token_urlsafe(30)
        _docker(
            "run", "--pull=never", "--detach", "--name", container, "-p", "127.0.0.1::9000",
            "--entrypoint", "/opt/bitnami/minio/bin/minio", "-e", "MINIO_ROOT_USER", "-e", "MINIO_ROOT_PASSWORD",
            "bitnamilegacy/minio:latest", "server", "/bitnami/minio/data", "--address", ":9000",
            env={**os.environ, "MINIO_ROOT_USER": user, "MINIO_ROOT_PASSWORD": secret},
        )
        try:
            endpoint = _docker("port", container, "9000/tcp")
            deadline = time.monotonic() + 60
            with httpx.Client(timeout=2, trust_env=False) as client:
                while time.monotonic() < deadline:
                    try:
                        response = client.get(f"http://{endpoint}/minio/health/live")
                    except httpx.HTTPError:
                        time.sleep(0.5)
                        continue
                    if response.status_code == 200:
                        break
                    time.sleep(0.5)
                else:
                    raise InfrastructureFault("隔离 MinIO 在 60 秒内未就绪")
            index = MySQLArtifactIndex(MySQLSettings(**asdict(fixture.database.settings)))
            index.apply_schema()
            backend = MinioArtifactBackend(MinioSettings(
                endpoint, user, secret, f"cda-unified-scratch-{suffix}", profile=DatabaseProfile.SCRATCH,
            ))
            backend.create_bucket()
            artifacts = ArtifactStore(root / "remote-cache", index=index, backend=backend)
            yield UnifiedMySQLFixture(fixture.database, artifacts, fixture.container_name)
        finally:
            _stop_and_remove(container)


__all__ = ["UnifiedMySQLFixture", "isolated_unified_mysql", "isolated_unified_storage", "seed_empty_ledger_checkpoint"]
