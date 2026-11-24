"""存储装配：从环境变量决定 Artifact 走本地、还是 MinIO + MySQL。

``CDA_STORAGE_BACKEND`` 只接受两个值：

* ``local``（默认）——纯本地文件系统，行为与历史版本一致；
* ``minio+mysql``——字节写 MinIO，元信息写 MySQL，本地目录作为同构缓存。

**fail-closed**：选了 ``minio+mysql`` 但配置不全，或 MySQL schema 未迁移，启动即失败，
不回退到本地。MinIO 的网络与桶存在性延迟到真实读写时检查：不可用时列表/摘要仍可
只读 MySQL，详情/导出/Canvas 由后端错误映射为 HTTP 503。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.errors import ConfigurationError
from app.models.enums import Phase
from app.observability.logging import get_logger
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
from app.storage.artifact_store import ArtifactStore
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

logger = get_logger("storage.factory")

BACKEND_ENV = "CDA_STORAGE_BACKEND"
LOCAL = "local"
MINIO_MYSQL = "minio+mysql"
_CHOICES = (LOCAL, MINIO_MYSQL)


@dataclass(frozen=True)
class StorageSettings:
    backend: str = LOCAL
    minio: MinioSettings | None = None
    mysql: MySQLSettings | None = None

    @property
    def remote(self) -> bool:
        return self.backend == MINIO_MYSQL

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> StorageSettings:
        source = os.environ if env is None else env
        raw = (source.get(BACKEND_ENV) or LOCAL).strip().lower()
        if raw not in _CHOICES:
            raise ConfigurationError(
                f"{BACKEND_ENV} 只接受 {' / '.join(_CHOICES)}", value=raw
            )
        minio = MinioSettings.from_env(source)
        mysql = MySQLSettings.from_env(source)
        if raw == LOCAL:
            leftovers = [
                name
                for name, value in (("minio", minio), ("mysql", mysql))
                if value is not None
            ]
            if leftovers:
                raise ConfigurationError(
                    f"已提供 {'/'.join(leftovers)} 配置但 {BACKEND_ENV}=local："
                    "要么改成 minio+mysql，要么清掉远程配置",
                    backend=raw,
                )
            return cls(backend=LOCAL)
        missing = [
            name
            for name, value in (("minio", minio), ("mysql", mysql))
            if value is None
        ]
        if missing:
            raise ConfigurationError(
                f"{BACKEND_ENV}=minio+mysql 但缺少 {'/'.join(missing)} 配置",
                backend=raw,
            )
        return cls(backend=MINIO_MYSQL, minio=minio, mysql=mysql)

    def describe(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "backend": self.backend,
            "configured": self.remote,
        }
        if self.minio is not None:
            payload["minio"] = self.minio.describe()
        if self.mysql is not None:
            payload["mysql"] = self.mysql.describe()
        return payload

    def build_store(self, root: Path | str, *, phase: Phase | None = None) -> ArtifactStore:
        """构造 store；远程模式只校验 MySQL，不把 MinIO 故障变成启动故障。"""
        if not self.remote:
            return ArtifactStore(root, phase=phase)

        if self.minio is None or self.mysql is None:  # pragma: no cover - from_env 已保证
            raise ConfigurationError("远程存储配置不完整")

        backend = MinioArtifactBackend(self.minio)
        index = MySQLArtifactIndex(self.mysql)
        index.ensure_schema()
        logger.info(
            "artifact storage configured",
            extra={
                "backend": MINIO_MYSQL,
                "minio_bucket": self.minio.bucket,
                "mysql_table": self.mysql.table,
            },
        )
        return ArtifactStore(root, phase=phase, backend=backend, index=index)
