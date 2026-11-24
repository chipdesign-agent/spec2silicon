"""统一脱敏：日志、错误、事件流与对外视图共用同一套规则。

规则边界（阶段 5）：

* 只做**文本/结构投影**，不改原始 Artifact、不改数据库里的内部字段；
* 覆盖范围：宿主路径（``/mnt/``、``C:\\``、``\\\\server``、仓库相对目录）、
  sha256 摘要、连接串（``mysql://`` / ``sqlite`` / ``minio://``）、
  ``host:port``、MinIO 桶名、Docker 版本号，以及环境里配置的秘密值；
* 秘密值来自环境变量键名（``*PASSWORD*`` / ``*SECRET*`` / ``*TOKEN*`` 等），
  以及调用方显式登记的一次性令牌；命中后整体替换为 ``<redacted>``。

本模块不允许依赖 ``app.errors``（:mod:`app.errors` 会反向引用这里），
保持"零内部依赖"，避免循环导入。
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Mapping
from typing import Any

PATH_PLACEHOLDER = "<path>"
DIGEST_PLACEHOLDER = "<digest>"
DSN_PLACEHOLDER = "<dsn>"
ENDPOINT_PLACEHOLDER = "<endpoint>"
BUCKET_PLACEHOLDER = "<bucket>"
VERSION_PLACEHOLDER = "<docker-version>"
URL_PLACEHOLDER = "<url>"
REDACTED = "<redacted>"

#: 键名里出现这些词即视为凭据字段（大小写不敏感）。
SENSITIVE_KEY_PARTS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "credential",
    "private_key",
    "api_key",
    "apikey",
    "access_key",
    "authorization",
    "cookie",
)

_SECRET_ENV_PARTS = ("PASSWORD", "PASSWD", "SECRET", "TOKEN", "API_KEY", "APIKEY", "ACCESS_KEY")
_SECRET_ENV_DENY = {"1", "0", "true", "false", "yes", "no", "on", "off", "none", "null", ""}

_URL_RE = re.compile(r"\b(?:https?|ftp|file)://[^\s\"'<>]+", re.IGNORECASE)
_DSN_RE = re.compile(
    r"\b(?:mysql|mariadb|postgres|postgresql|sqlite|sqlite3|minio|s3|redis|amqp|mongodb|mssql)"
    r"(?:\+\w+)?://[^\s\"'<>]*",
    re.IGNORECASE,
)
_SQLITE_RE = re.compile(r"\bsqlite3?\b", re.IGNORECASE)
_SHA_RE = re.compile(r"\bsha256:[0-9a-fA-F]{8,64}\b")
_HEX_RE = re.compile(r"\b[0-9a-fA-F]{64}\b")
_DOCKER_VERSION_RE = re.compile(r"\bServer Version:?\s*[0-9][\w.+-]*", re.IGNORECASE)
_WIN_PATH_RE = re.compile(r"\b[A-Za-z]:\\[^\s\"'<>|]*")
_UNC_PATH_RE = re.compile(r"\\\\[^\s\"'<>|]+")
#: POSIX 绝对路径；显式放过 API 路由（``/v2/...``、``/api/...``）与带协议的引用
#: （``artifact://...``、``http://...``），避免把协议分隔符当成宿主路径。
_POSIX_PATH_RE = re.compile(
    r"(?<![\w:/<>])/(?!/v[123](?:/|$)|/api(?:/|$)|/health$|/docs$)"
    r"(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+"
)
_REL_PATH_RE = re.compile(
    r"(?<![\w/.-])(?:examples|app|scratch|runs|artifacts|tests|web|docs|scripts|bench|"
    r"docker|config|out)/[A-Za-z0-9._/-]*"
)
#: ``host:port``：主机部分必须以字母开头（或为 IPv4），避免把 ``07:15`` 这类时刻当作端点。
_ENDPOINT_RE = re.compile(
    r"(?<![\w.])(?:[A-Za-z][A-Za-z0-9._-]*|\d{1,3}(?:\.\d{1,3}){3}):[0-9]{2,5}\b"
)
_BUCKET_RE = re.compile(r"\bcda-artifacts-[A-Za-z0-9_-]+\b")

_lock = threading.Lock()
_registered: set[str] = set()
_secret_cache: tuple[str, ...] | None = None
_bucket_cache: tuple[str, ...] | None = None


def sensitive_key(key: object) -> bool:
    """键名是否属于凭据字段（供事件写入与视图投影复用）。"""

    lowered = str(key).lower()
    return any(part in lowered for part in SENSITIVE_KEY_PARTS)


def _env_secret_values(env: Mapping[str, str] | None) -> tuple[str, ...]:
    source = os.environ if env is None else env
    found: set[str] = set()
    for key, value in source.items():
        upper = key.upper()
        if not any(part in upper for part in _SECRET_ENV_PARTS):
            continue
        text = (value or "").strip()
        if len(text) < 6 or text.lower() in _SECRET_ENV_DENY:
            continue
        found.add(text)
    return tuple(sorted(found, key=len, reverse=True))


def _env_bucket_values(env: Mapping[str, str] | None) -> tuple[str, ...]:
    source = os.environ if env is None else env
    return tuple(
        sorted(
            {
                (value or "").strip()
                for key, value in source.items()
                if key.upper().endswith("_BUCKET") and (value or "").strip()
            },
            key=len,
            reverse=True,
        )
    )


def refresh(env: Mapping[str, str] | None = None) -> None:
    """重新读取环境里的秘密值与桶名（测试与启动时可显式调用）。"""

    global _secret_cache, _bucket_cache
    with _lock:
        _secret_cache = _env_secret_values(env)
        _bucket_cache = _env_bucket_values(env)


def register_secret(value: str) -> None:
    """登记一次性/运行时生成的非环境秘密（例如刚签发的服务令牌）。"""

    text = (value or "").strip()
    if len(text) < 6:
        return
    with _lock:
        _registered.add(text)


def _secrets() -> tuple[str, ...]:
    global _secret_cache
    with _lock:
        if _secret_cache is None:
            _secret_cache = _env_secret_values(None)
        registered = tuple(sorted(_registered, key=len, reverse=True))
    return (*registered, *_secret_cache)


def _buckets() -> tuple[str, ...]:
    global _bucket_cache
    with _lock:
        if _bucket_cache is None:
            _bucket_cache = _env_bucket_values(None)
        return _bucket_cache


def _scrub_locations(text: str) -> str:
    """清掉路径、连接串、端点、桶名与 Docker 版本；**保留内容摘要**。"""

    result = text
    for secret in _secrets():
        if secret and secret in result:
            result = result.replace(secret, REDACTED)
    for bucket in _buckets():
        if bucket and bucket in result:
            result = result.replace(bucket, BUCKET_PLACEHOLDER)
    result = _DSN_RE.sub(DSN_PLACEHOLDER, result)
    result = _URL_RE.sub(URL_PLACEHOLDER, result)
    result = _SQLITE_RE.sub(DSN_PLACEHOLDER, result)
    result = _BUCKET_RE.sub(BUCKET_PLACEHOLDER, result)
    result = _DOCKER_VERSION_RE.sub(VERSION_PLACEHOLDER, result)
    result = _WIN_PATH_RE.sub(PATH_PLACEHOLDER, result)
    result = _UNC_PATH_RE.sub(PATH_PLACEHOLDER, result)
    result = _REL_PATH_RE.sub(PATH_PLACEHOLDER, result)
    result = _POSIX_PATH_RE.sub(PATH_PLACEHOLDER, result)
    result = _ENDPOINT_RE.sub(ENDPOINT_PLACEHOLDER, result)
    return result


def redact_locations(text: str) -> str:
    """只清位置类信息（路径/连接串/端点/桶名/Docker 版本），不碰内容摘要。

    用于运行报告这类**证据正文**：``sha256:...`` 是报告自身的身份，删掉就无法
    校验证据一致性；服务器实现细节（宿主路径、数据库地址、桶名、引擎版本）仍须清掉。
    """

    if not text:
        return text
    return _scrub_locations(text)


def redact_text(text: str) -> str:
    """把一段文本里可能泄漏的路径、摘要、连接串与秘密替换成占位符。"""

    if not text:
        return text
    result = _scrub_locations(text)
    result = _SHA_RE.sub(DIGEST_PLACEHOLDER, result)
    result = _HEX_RE.sub(DIGEST_PLACEHOLDER, result)
    return result


def redact_value(value: Any, *, key: object | None = None) -> Any:
    """递归脱敏：dict / list / tuple / str；数字与布尔原样保留。"""
    if isinstance(value, Mapping):
        return {
            str(item_key): (
                REDACTED
                if sensitive_key(item_key) and isinstance(item_value, str) and item_value
                else redact_value(item_value, key=item_key)
            )
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_value(item, key=key) for item in value]
    if isinstance(value, str):
        if key is not None and sensitive_key(key) and value:
            return REDACTED
        return redact_text(value)
    return value


def redact_locations_value(value: Any, *, key: object | None = None) -> Any:
    """递归版 :func:`redact_locations`：适合事件负载与报告等证据体。"""

    if isinstance(value, Mapping):
        return {
            str(item_key): (
                REDACTED
                if sensitive_key(item_key) and isinstance(item_value, str) and item_value
                else redact_locations_value(item_value, key=item_key)
            )
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_locations_value(item, key=key) for item in value]
    if isinstance(value, str):
        if key is not None and sensitive_key(key) and value:
            return REDACTED
        return redact_locations(value)
    return value


def public_error_payload(
    code: str, message: str, context: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """错误响应的公开投影：保留 code / message 结构，抹掉 context 中的内部细节。"""

    payload: dict[str, Any] = {"code": code, "message": redact_text(message)}
    if context:
        payload["context"] = redact_value(dict(context))
    return payload


__all__ = [
    "BUCKET_PLACEHOLDER",
    "DIGEST_PLACEHOLDER",
    "DSN_PLACEHOLDER",
    "ENDPOINT_PLACEHOLDER",
    "PATH_PLACEHOLDER",
    "REDACTED",
    "SENSITIVE_KEY_PARTS",
    "VERSION_PLACEHOLDER",
    "public_error_payload",
    "redact_locations",
    "redact_locations_value",
    "redact_text",
    "redact_value",
    "refresh",
    "register_secret",
    "sensitive_key",
]
