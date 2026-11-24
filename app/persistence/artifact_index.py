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
* 阶段 4 起表结构只由迁移命令建立；启动路径 :meth:`ensure_schema` 只读校验
  迁移标记与表存在性，不做隐式建表。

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
from app.persistence.db_profiles import (
    DatabaseProfile,
    credentials_from_env,
    require_disposable,
    require_disposable_name,
)
from app.persistence.schema import (
    MIGRATIONS_TABLE,
    Migration,
    apply_migrations,
    verify_migrations,
)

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
    profile: DatabaseProfile = DatabaseProfile.MAIN

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        profile: DatabaseProfile | str | None = None,
    ) -> MySQLSettings | None:
        source = os.environ if env is None else env
        credentials = credentials_from_env(source, profile=profile)
        if credentials is None:
            return None
        table = (source.get(TABLE_ENV) or DEFAULT_TABLE).strip() or DEFAULT_TABLE
        if not table.replace("_", "").isalnum():
            raise ConfigurationError("CDA_MYSQL_TABLE 只允许字母数字与下划线", value=table)
        return cls(
            host=credentials.host,
            user=credentials.user,
            password=credentials.password,
            database=credentials.database,
            port=credentials.port,
            table=table,
            profile=credentials.profile,
        )

    def describe(self) -> dict[str, Any]:
        """可安全写进 health 的摘要（不含密码）。"""
        return {
            "backend": "mysql",
            "profile": self.profile.value,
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
        """只读校验 artifacts 迁移；缺表时提示显式迁移。"""

        if self._schema_ready:
            return
        try:
            with self.connection() as conn:
                verify_migrations(
                    conn, (artifacts_migration(self._settings.table),), scope="Artifact 索引"
                )
        except (StorageBackendError, ConfigurationError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError("校验 artifacts 表失败", error=str(exc)) from exc
        self._schema_ready = True

    def apply_schema(self, *, allow_production: bool = False) -> tuple[str, ...]:
        """仅迁移命令调用：建立 artifacts 表并写迁移标记。"""

        require_disposable(
            self._settings.database,
            profile=self._settings.profile,
            allow_production=allow_production,
        )
        try:
            with self.connection() as conn:
                performed = apply_migrations(
                    conn, (artifacts_migration(self._settings.table),)
                )
        except (StorageBackendError, ConfigurationError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError("迁移 artifacts 表失败", error=str(exc)) from exc
        self._schema_ready = False
        return performed

    def reset_schema(self) -> None:
        """删除 Artifact 索引表及其迁移标记；main 一律拒绝。

        共享的迁移标记表保留给其它迁移使用，只移除 ``base_artifacts`` 一行。
        """

        require_disposable_name(
            self._settings.database, profile=self._settings.profile, kind="数据库"
        )
        try:
            with self.connection() as conn, conn.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*) AS total FROM information_schema.tables "
                    "WHERE table_schema = DATABASE() AND table_name = %s",
                    (MIGRATIONS_TABLE,),
                )
                marker_exists = int((cursor.fetchone() or {"total": 0})["total"]) > 0
                if marker_exists:
                    cursor.execute(
                        f"DELETE FROM `{MIGRATIONS_TABLE}` WHERE migration = %s",
                        ("base_artifacts",),
                    )
                cursor.execute(f"DROP TABLE IF EXISTS `{self._settings.table}`")
        except (StorageBackendError, ConfigurationError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError("重置 Artifact 索引失败", error=str(exc)) from exc
        self._schema_ready = False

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


def artifacts_migration(table: str = DEFAULT_TABLE) -> Migration:
    """Artifact 索引的迁移单元；表名经 ``MySQLSettings`` 白名单校验。"""

    return Migration("base_artifacts", (SCHEMA_TEMPLATE.format(table=table),))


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
