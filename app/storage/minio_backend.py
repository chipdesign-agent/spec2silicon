"""MinIO / S3 兼容后端：Artifact 字节的权威副本。

配置全部走环境变量（红线 7：不硬编码凭据）：

* ``CDA_MINIO_ENDPOINT``  — ``host:port``，例如 ``127.0.0.1:9000``
* ``CDA_MINIO_ACCESS_KEY`` / ``CDA_MINIO_SECRET_KEY``
* ``CDA_MINIO_<PROFILE>_BUCKET`` — 默认 ``cda-artifacts-<profile>``；
  main 兼容旧 ``CDA_MINIO_BUCKET``，test/scratch 不回退
* ``CDA_MINIO_SECURE``     — ``1`` 走 TLS，默认 ``0``
* ``CDA_MINIO_REGION``     — 可选

未配置时 :meth:`MinioSettings.from_env` 返回 ``None``；**部分配置**视为错误，
不做"猜一个默认值"的静默降级。
"""

from __future__ import annotations

import io
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from minio import Minio
from minio.error import S3Error

from app.errors import (
    ArtifactNotFoundError,
    ConfigurationError,
    StorageBackendError,
)
from app.observability.logging import get_logger
from app.persistence.db_profiles import (
    DatabaseProfile,
    require_disposable_name,
    resolve_profile,
)

logger = get_logger("storage.minio")

ENDPOINT_ENV = "CDA_MINIO_ENDPOINT"
ACCESS_KEY_ENV = "CDA_MINIO_ACCESS_KEY"
SECRET_KEY_ENV = "CDA_MINIO_SECRET_KEY"
BUCKET_ENV = "CDA_MINIO_BUCKET"
SECURE_ENV = "CDA_MINIO_SECURE"
REGION_ENV = "CDA_MINIO_REGION"

DEFAULT_BUCKET = "cda-artifacts-main"
_MISSING_KEY_CODES = {"NoSuchKey", "NoSuchObject", "NoSuchBucket"}


@dataclass(frozen=True)
class MinioSettings:
    endpoint: str
    access_key: str
    secret_key: str
    bucket: str = DEFAULT_BUCKET
    secure: bool = False
    region: str | None = None
    profile: DatabaseProfile = DatabaseProfile.MAIN

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        profile: DatabaseProfile | str | None = None,
    ) -> MinioSettings | None:
        source = os.environ if env is None else env
        values = {
            ENDPOINT_ENV: (source.get(ENDPOINT_ENV) or "").strip(),
            ACCESS_KEY_ENV: (source.get(ACCESS_KEY_ENV) or "").strip(),
            SECRET_KEY_ENV: (source.get(SECRET_KEY_ENV) or "").strip(),
        }
        provided = {key: value for key, value in values.items() if value}
        if not provided:
            return None
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise ConfigurationError(
                "MinIO 配置不完整：必须同时提供 endpoint / access key / secret key",
                missing=missing,
            )
        secure_raw = (source.get(SECURE_ENV) or "0").strip().lower()
        if secure_raw not in {"0", "1", "true", "false", "yes", "no"}:
            raise ConfigurationError("CDA_MINIO_SECURE 只接受 0/1", value=secure_raw)
        selected = resolve_profile(profile, env=source)
        scoped_bucket = f"CDA_MINIO_{selected.value.upper()}_BUCKET"
        legacy_bucket = source.get(BUCKET_ENV) if selected is DatabaseProfile.MAIN else None
        default_bucket = f"cda-artifacts-{selected.value}"
        bucket = (source.get(scoped_bucket) or legacy_bucket or default_bucket).strip()
        return cls(
            endpoint=values[ENDPOINT_ENV],
            access_key=values[ACCESS_KEY_ENV],
            secret_key=values[SECRET_KEY_ENV],
            bucket=bucket or default_bucket,
            secure=secure_raw in {"1", "true", "yes"},
            region=(source.get(REGION_ENV) or "").strip() or None,
            profile=selected,
        )

    def describe(self) -> dict[str, Any]:
        """可安全写进日志/health 的摘要（不含密钥）。"""
        return {
            "backend": "minio",
            "profile": self.profile.value,
            "endpoint": self.endpoint,
            "bucket": self.bucket,
            "secure": self.secure,
            "region": self.region,
            "access_key_set": bool(self.access_key),
            "secret_key_set": bool(self.secret_key),
        }


class MinioArtifactBackend:
    """把 ``ArtifactRef.relative_path`` 直接当作 object key。"""

    def __init__(self, settings: MinioSettings, *, client: Minio | None = None) -> None:
        self._settings = settings
        self._client = client or Minio(
            settings.endpoint,
            access_key=settings.access_key,
            secret_key=settings.secret_key,
            secure=settings.secure,
            region=settings.region,
        )
        self._bucket_ready = False

    @property
    def name(self) -> str:
        return "minio"

    @property
    def settings(self) -> MinioSettings:
        return self._settings

    # ------------------------------------------------------------------ 桶

    def require_bucket(self) -> None:
        """运行期只读检查桶存在性；绝不隐式建桶。"""

        if self._bucket_ready:
            return
        bucket = self._settings.bucket
        try:
            exists = self._client.bucket_exists(bucket)
        except Exception as exc:  # noqa: BLE001 - 统一映射为存储后端错误
            raise StorageBackendError(
                "MinIO 桶不可用", bucket=bucket, error=str(exc)
            ) from exc
        if not exists:
            raise StorageBackendError(
                "MinIO 桶不存在；请先执行 db-init 的桶初始化步骤", bucket=bucket
            )
        self._bucket_ready = True

    def ensure_bucket(self) -> None:
        """兼容旧调用名；语义已改为只读检查，不再创建。"""

        self.require_bucket()

    def create_bucket(self) -> None:
        """仅显式初始化入口调用；运行期读写仍只检查桶，不隐式创建。

        main 桶可以由 ``db-init`` / ``minio-init`` 幂等创建；清空桶仍受
        ``require_disposable_name`` 保护，生产桶永远不提供清理入口。
        """

        bucket = self._settings.bucket
        try:
            if not self._client.bucket_exists(bucket):
                self._client.make_bucket(bucket)
                logger.info("minio bucket created", extra={"bucket": bucket})
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError("创建 MinIO 桶失败", bucket=bucket, error=str(exc)) from exc
        self._bucket_ready = True

    def clear_bucket(self) -> int:
        """仅清空 test/scratch 桶内对象；不删除桶本身，main 一律拒绝。"""

        require_disposable_name(
            self._settings.bucket, profile=self._settings.profile, kind="MinIO 桶"
        )
        self.require_bucket()
        removed = 0
        try:
            for key, _size in self.list_prefix(""):
                self._client.remove_object(self._settings.bucket, key)
                removed += 1
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError(
                "清空 MinIO 测试桶失败", bucket=self._settings.bucket, error=str(exc)
            ) from exc
        return removed

    # ------------------------------------------------------------------ 读写

    def put(self, key: str, data: bytes, *, media_type: str) -> None:
        self.require_bucket()
        try:
            self._client.put_object(
                self._settings.bucket,
                key,
                io.BytesIO(data),
                length=len(data),
                content_type=media_type or "application/octet-stream",
            )
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError(
                "写入 MinIO 失败", bucket=self._settings.bucket, key=key, error=str(exc)
            ) from exc

    def put_if_absent(self, key: str, data: bytes, *, media_type: str) -> bool:
        """原子创建对象。返回 False 表示已存在；调用方仍须复核已有字节。"""
        self.require_bucket()
        try:
            # MinIO SDK 的 put_object 不暴露条件头。复用其签名请求及区域处理，
            # 使用单次 PUT 保留服务端前置条件；不能降级到无条件 PUT。
            self._client._execute(
                "PUT", self._settings.bucket, key, body=data,
                headers={"Content-Type": media_type, "If-None-Match": "*"},
            )
        except S3Error as exc:
            if exc.code == "PreconditionFailed":
                return False
            raise StorageBackendError("条件创建 MinIO 对象失败", key=key, code=exc.code) from exc
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError("条件创建 MinIO 对象失败", key=key) from exc
        return True

    def get(self, key: str) -> bytes:
        self.require_bucket()
        response = None
        try:
            response = self._client.get_object(self._settings.bucket, key)
            return response.read()
        except S3Error as exc:
            if exc.code in _MISSING_KEY_CODES:
                raise ArtifactNotFoundError(
                    "对象存储里没有该 Artifact", bucket=self._settings.bucket, key=key
                ) from exc
            raise StorageBackendError(
                "读取 MinIO 失败", bucket=self._settings.bucket, key=key, error=str(exc)
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError(
                "读取 MinIO 失败", bucket=self._settings.bucket, key=key, error=str(exc)
            ) from exc
        finally:
            if response is not None:
                response.close()
                response.release_conn()

    def exists(self, key: str) -> bool:
        self.require_bucket()
        try:
            self._client.stat_object(self._settings.bucket, key)
            return True
        except S3Error as exc:
            if exc.code in _MISSING_KEY_CODES:
                return False
            raise StorageBackendError(
                "查询 MinIO 对象失败", bucket=self._settings.bucket, key=key, error=str(exc)
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError(
                "查询 MinIO 对象失败", bucket=self._settings.bucket, key=key, error=str(exc)
            ) from exc

    # ------------------------------------------------------------------ 列举

    def list_prefix(self, prefix: str) -> list[tuple[str, int]]:
        """列举前缀下的对象，返回 ``(key, size_bytes)``。

        用途只有一个：从对象存储里的 ``meta.json`` 重建 MySQL 元信息索引
        （见 :meth:`app.storage.artifact_store.ArtifactStore.rebuild_index`）。
        不排序、不分页；调用方自己按 key 过滤。
        """
        self.require_bucket()
        try:
            return [
                (item.object_name, int(item.size or 0))
                for item in self._client.list_objects(
                    self._settings.bucket, prefix=prefix, recursive=True
                )
            ]
        except Exception as exc:  # noqa: BLE001 - 统一映射为存储后端错误
            raise StorageBackendError(
                "列举 MinIO 对象失败",
                bucket=self._settings.bucket,
                prefix=prefix,
                error=str(exc),
            ) from exc

    # ------------------------------------------------------------------ 探测

    def probe(self) -> dict[str, Any]:
        """``/health`` 用：绝不抛异常，也不暴露密钥。"""
        payload = self._settings.describe()
        try:
            self.require_bucket()
        except Exception as exc:  # noqa: BLE001
            payload["available"] = False
            payload["detail"] = str(exc)
            return payload
        payload["available"] = True
        payload["detail"] = f"bucket {self._settings.bucket} reachable"
        return payload
