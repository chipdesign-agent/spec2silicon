"""MySQL 侧的 Artifact 元信息索引。

用户要求的分层：**元信息进 MySQL，文件字节进 MinIO**。本模块只存可检索、可校验的
字段（run_id / name / version / checksum / kind / media_type / size_bytes / object_key），
不存文件内容。

约定：

* **只增不删**：同一 ``(run_id, name, version)`` 重复登记且 checksum 一致时视为幂等成功；
  只有"同一版本、不同内容"才是完整性错误（拒绝覆盖历史）；
* 索引是 MinIO 之上的**物化视图**：必须能被重放与重建
  （见 :meth:`app.storage.artifact_store.ArtifactStore.rebuild_index`）；
* 每次操作独立连接（API 线程与 worker 线程共用同一实例也安全）；
* 表结构由 ``CREATE TABLE IF NOT EXISTS`` 建立，不改已有表、不做隐式迁移。

配置全部走环境变量（红线 7）：

* ``CDA_MYSQL_HOST`` / ``CDA_MYSQL_PORT`` / ``CDA_MYSQL_USER``
* ``CDA_MYSQL_PASSWORD`` / ``CDA_MYSQL_DATABASE`` / ``CDA_MYSQL_TABLE``（默认 ``artifacts``）
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pymysql
from pymysql.cursors import DictCursor

from app.errors import (
    ArtifactIntegrityError,
    ConfigurationError,
    StorageBackendError,
)
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, Phase
from app.observability.logging import get_logger

logger = get_logger("persistence.artifact_index")

HOST_ENV = "CDA_MYSQL_HOST"
PORT_ENV = "CDA_MYSQL_PORT"
USER_ENV = "CDA_MYSQL_USER"
PASSWORD_ENV = "CDA_MYSQL_PASSWORD"
DATABASE_ENV = "CDA_MYSQL_DATABASE"
TABLE_ENV = "CDA_MYSQL_TABLE"

DEFAULT_PORT = 3306
DEFAULT_TABLE = "artifacts"

#: MySQL ``ER_DUP_ENTRY``：只有它是"同一版本重复登记"，其它 IntegrityError 仍按故障报。
DUPLICATE_ENTRY = 1062

SCHEMA_TEMPLATE = """
CREATE TABLE IF NOT EXISTS `{table}` (
    run_id       VARCHAR(128) NOT NULL,
    name         VARCHAR(128) NOT NULL,
    version      INT NOT NULL,
    filename     VARCHAR(200) NOT NULL,
    checksum     CHAR(71) NOT NULL,
    size_bytes   BIGINT NOT NULL,
    media_type   VARCHAR(128) NOT NULL,
    kind         VARCHAR(64) NOT NULL,
    phase        VARCHAR(32) NULL,
    duplicate_of INT NULL,
    object_key   VARCHAR(512) NOT NULL,
    created_at   DATETIME(6) NOT NULL,
    PRIMARY KEY (run_id, name, version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
"""

_COLUMNS = (
    "run_id, name, version, filename, checksum, size_bytes, media_type, "
    "kind, phase, duplicate_of, object_key, created_at"
)


@dataclass(frozen=True)
class MySQLSettings:
    host: str
    user: str
    password: str
    database: str
    port: int = DEFAULT_PORT
    table: str = DEFAULT_TABLE

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> MySQLSettings | None:
        source = os.environ if env is None else env
        host = (source.get(HOST_ENV) or "").strip()
        user = (source.get(USER_ENV) or "").strip()
        database = (source.get(DATABASE_ENV) or "").strip()
        if not any((host, user, database)):
            return None
        missing = [
            key
            for key, value in ((HOST_ENV, host), (USER_ENV, user), (DATABASE_ENV, database))
            if not value
        ]
        if missing:
            raise ConfigurationError(
                "MySQL 配置不完整：host / user / database 必须同时提供", missing=missing
            )

        raw_port = (source.get(PORT_ENV) or str(DEFAULT_PORT)).strip()
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise ConfigurationError("CDA_MYSQL_PORT 必须是整数", value=raw_port) from exc
        if not (0 < port < 65536):
            raise ConfigurationError("CDA_MYSQL_PORT 越界", value=port)

        table = (source.get(TABLE_ENV) or DEFAULT_TABLE).strip() or DEFAULT_TABLE
        if not table.replace("_", "").isalnum():
            raise ConfigurationError("CDA_MYSQL_TABLE 只允许字母数字与下划线", value=table)

        return cls(
            host=host,
            user=user,
            password=source.get(PASSWORD_ENV) or "",
            database=database,
            port=port,
            table=table,
        )

    def describe(self) -> dict[str, Any]:
        """可安全写进 health 的摘要（不含密码）。"""
        return {
            "backend": "mysql",
            "host": self.host,
            "port": self.port,
            "database": self.database,
            "table": self.table,
            "user": self.user,
            "password_set": bool(self.password),
        }


class MySQLArtifactIndex:
    """Artifact 元信息索引；不做内容校验（校验由 ArtifactStore 负责）。"""

    def __init__(self, settings: MySQLSettings) -> None:
        self._settings = settings
        self._schema_ready = False

    @property
    def name(self) -> str:
        return "mysql"

    @property
    def settings(self) -> MySQLSettings:
        return self._settings

    # ------------------------------------------------------------------ 连接

    @contextmanager
    def connection(self) -> Iterator[pymysql.connections.Connection]:
        try:
            conn = pymysql.connect(
                host=self._settings.host,
                port=self._settings.port,
                user=self._settings.user,
                password=self._settings.password,
                database=self._settings.database,
                charset="utf8mb4",
                cursorclass=DictCursor,
                autocommit=True,
                connect_timeout=5,
                read_timeout=15,
                write_timeout=15,
            )
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError(
                "连接 MySQL 失败",
                host=self._settings.host,
                port=self._settings.port,
                database=self._settings.database,
                error=str(exc),
            ) from exc
        try:
            yield conn
        finally:
            conn.close()

    def ensure_schema(self) -> None:
        if self._schema_ready:
            return
        sql = SCHEMA_TEMPLATE.format(table=self._settings.table)
        try:
            with self.connection() as conn, conn.cursor() as cursor:
                cursor.execute(sql)
        except StorageBackendError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError(
                "创建 artifacts 表失败", table=self._settings.table, error=str(exc)
            ) from exc
        self._schema_ready = True

    # ------------------------------------------------------------------ 写

    def record(self, ref: ArtifactRef) -> None:
        """幂等登记一条元信息。

        版本号由 :class:`ArtifactStore` 分配（起点取本地与索引的较大者，最终由
        ``mkdir`` 仲裁），所以索引里可能已经有同一版本：

        * checksum 一致 → 视为幂等重放，正常返回（缓存重建 / 跨机器重跑路径）；
        * checksum 不同 → ``ArtifactIntegrityError``，绝不覆盖历史内容。
        """
        self.ensure_schema()
        params = (
            ref.run_id,
            ref.name,
            ref.version,
            ref.filename,
            ref.checksum,
            ref.size_bytes,
            ref.media_type,
            ref.kind.value,
            None if ref.phase is None else ref.phase.name,
            ref.duplicate_of,
            ref.relative_path,
            ref.created_at.astimezone(UTC).replace(tzinfo=None),
        )
        placeholders = ", ".join(["%s"] * len(params))
        sql = f"INSERT INTO `{self._settings.table}` ({_COLUMNS}) VALUES ({placeholders})"
        try:
            with self.connection() as conn, conn.cursor() as cursor:
                cursor.execute(sql, params)
            return
        except StorageBackendError:
            raise
        except pymysql.err.IntegrityError as exc:
            code = exc.args[0] if exc.args else None
            if code == DUPLICATE_ENTRY:
                existing = self.get(ref.run_id, ref.name, ref.version)
                if existing is not None and existing.checksum == ref.checksum:
                    logger.info(
                        "artifact meta already indexed",
                        extra={
                            "run_id": ref.run_id,
                            "name": ref.name,
                            "version": ref.version,
                        },
                    )
                    return
                raise ArtifactIntegrityError(
                    "同一 Artifact 版本已存在且内容不同，拒绝覆盖历史",
                    run_id=ref.run_id,
                    name=ref.name,
                    version=ref.version,
                    expected=None if existing is None else existing.checksum,
                    actual=ref.checksum,
                    error=str(exc),
                ) from exc
            raise StorageBackendError(
                "写入 artifacts 元信息失败",
                run_id=ref.run_id,
                name=ref.name,
                version=ref.version,
                error=str(exc),
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError(
                "写入 artifacts 元信息失败",
                run_id=ref.run_id,
                name=ref.name,
                version=ref.version,
                error=str(exc),
            ) from exc

    # ------------------------------------------------------------------ 读

    def _query(self, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        self.ensure_schema()
        try:
            with self.connection() as conn, conn.cursor() as cursor:
                cursor.execute(sql, params)
                rows = cursor.fetchall()
        except StorageBackendError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError("查询 artifacts 失败", error=str(exc)) from exc
        return list(rows)

    def versions(self, run_id: str, name: str) -> list[ArtifactRef]:
        rows = self._query(
            f"SELECT {_COLUMNS} FROM `{self._settings.table}` "
            "WHERE run_id = %s AND name = %s ORDER BY version ASC",
            (run_id, name),
        )
        return [_row_to_ref(row) for row in rows]

    def latest(self, run_id: str, name: str) -> ArtifactRef | None:
        refs = self.versions(run_id, name)
        return refs[-1] if refs else None

    def get(self, run_id: str, name: str, version: int) -> ArtifactRef | None:
        rows = self._query(
            f"SELECT {_COLUMNS} FROM `{self._settings.table}` "
            "WHERE run_id = %s AND name = %s AND version = %s",
            (run_id, name, version),
        )
        return _row_to_ref(rows[0]) if rows else None

    def list_runs(self) -> list[str]:
        """全部 run id（去重）。

        ``ArtifactStore.iter_runs()`` 用它补齐"本地缓存已删但对象存储仍在"的 run：
        本地目录可删，索引才是元信息权威。
        """
        rows = self._query(
            f"SELECT DISTINCT run_id FROM `{self._settings.table}` ORDER BY run_id ASC",
            (),
        )
        return [str(row["run_id"]) for row in rows]

    def list_run(self, run_id: str) -> list[ArtifactRef]:
        rows = self._query(
            f"SELECT {_COLUMNS} FROM `{self._settings.table}` "
            "WHERE run_id = %s ORDER BY name ASC, version ASC",
            (run_id,),
        )
        return [_row_to_ref(row) for row in rows]

    def count(self) -> int:
        rows = self._query(f"SELECT COUNT(*) AS total FROM `{self._settings.table}`", ())
        total = rows[0]["total"] if rows else 0
        return int(total)

    # ------------------------------------------------------------------ 探测

    def probe(self) -> dict[str, Any]:
        """``/health`` 用：绝不抛异常，也不暴露密码。"""
        payload = self._settings.describe()
        try:
            with self.connection() as conn, conn.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) AS total FROM information_schema.tables "
                    "WHERE table_schema = %s AND table_name = %s",
                    (self._settings.database, self._settings.table),
                )
                row = cursor.fetchone() or {"total": 0}
                exists = int(row["total"]) > 0
                payload["table_exists"] = exists
                payload["available"] = True
                payload["detail"] = "connected"
        except Exception as exc:  # noqa: BLE001
            payload["available"] = False
            payload["table_exists"] = False
            payload["detail"] = str(exc)
        return payload


def _row_to_ref(row: Mapping[str, Any]) -> ArtifactRef:
    created = row["created_at"]
    # 驱动只会返回 datetime；非 datetime 分支仅为类型收窄
    created_at = (
        created.replace(tzinfo=UTC) if isinstance(created, datetime) else datetime.now(UTC)
    )
    phase_raw = row["phase"]
    return ArtifactRef(
        run_id=str(row["run_id"]),
        name=str(row["name"]),
        version=int(row["version"]),
        filename=str(row["filename"]),
        checksum=str(row["checksum"]),
        size_bytes=int(row["size_bytes"]),
        media_type=str(row["media_type"]),
        kind=ArtifactKind(str(row["kind"])),
        phase=None if phase_raw is None else Phase[str(phase_raw)],
        created_at=created_at,
        duplicate_of=None if row["duplicate_of"] is None else int(row["duplicate_of"]),
    )
