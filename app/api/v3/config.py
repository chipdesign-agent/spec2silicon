"""企业 v3 运行配置（A 批）：只从环境变量读取，不在代码中写死主机与端口。

与 v2 的关系：

* 存储构成继续复用 ``CDA_STORAGE_BACKEND`` / ``CDA_MYSQL_*`` / MinIO 配置；
* 企业模式要求 MySQL 平台库（身份、会话、审计、历史映射），缺失即启动失败；
* ``CDA_PLATFORM_LEGACY_API`` 只用于显式声明是否仍挂载旧 v2 入口，默认关闭。
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from app.errors import ConfigurationError
from app.security.auth_mode import AUTH_MODE_ENV, AuthMode, parse_auth_mode
from app.security.local_account import PASSWORD_HASH_ENV, USERNAME_ENV
from app.security.session import DEFAULT_SESSION_TTL_S, MAX_SESSION_TTL_S
from app.storage.factory import StorageSettings

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ARTIFACTS_ROOT = REPO_ROOT / "artifacts"

ARTIFACTS_DIR_ENV = "CHIPDESIGN_ARTIFACTS_DIR"
MODE_ENV = "CDA_PLATFORM_MODE"
SESSION_TTL_ENV = "CDA_SESSION_TTL_S"
BREAK_GLASS_ENV = "CDA_PLATFORM_ALLOW_PRIVATE_BREAK_GLASS"
LEGACY_API_ENV = "CDA_PLATFORM_LEGACY_API"
UNIFIED_SCRATCH_IMAGE_ID_ENV = "CDA_UNIFIED_SCRATCH_IMAGE_ID"
UNIFIED_SCRATCH_FROZEN_IMAGE_ID_ENV = "CDA_UNIFIED_SCRATCH_FROZEN_IMAGE_ID"
UNIFIED_SCRATCH_ADVANCED_IMAGE_ID_ENV = "CDA_UNIFIED_SCRATCH_ADVANCED_IMAGE_ID"
#: IDE 列表分页游标的 HMAC 签名密钥；未配置时列表端点 fail-closed，不退化为无签名游标。
IDE_CURSOR_KEY_ENV = "CDA_IDE_CURSOR_KEY"
MIN_CURSOR_KEY_BYTES = 32

ENTERPRISE_MODE = "enterprise"


def _flag(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


def _parse_cursor_key(raw: str | None) -> bytes | None:
    """解析游标签名密钥；未配置返回 ``None``，配置了但非法直接报错。"""

    text = (raw or "").strip()
    if not text:
        return None
    candidate: bytes | None = None
    if len(text) == MIN_CURSOR_KEY_BYTES * 2:
        try:
            candidate = bytes.fromhex(text)
        except ValueError:
            candidate = None
    if candidate is None:
        try:
            candidate = base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError):
            candidate = None
    if candidate is None or len(candidate) < MIN_CURSOR_KEY_BYTES:
        raise ConfigurationError(
            f"{IDE_CURSOR_KEY_ENV} 必须是至少 {MIN_CURSOR_KEY_BYTES} 字节的 base64 或 64 位十六进制",
            env=IDE_CURSOR_KEY_ENV,
            length=len(text),
        )
    return candidate


@dataclass(frozen=True)
class EnterpriseSettings:
    """v3 应用的运行配置；OIDC 的具体参数由 :class:`OidcSettings` 单独解析。"""

    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT
    storage: StorageSettings = StorageSettings()
    session_ttl_s: int = DEFAULT_SESSION_TTL_S
    allow_private_break_glass: bool = False
    legacy_api: bool = False
    #: 鉴权入口；默认 oidc 与阶段 2 之前的部署一致（改回它就等于回滚）。
    auth_mode: AuthMode = AuthMode.OIDC
    #: 本地开发者交互式登录；密码只接受仓库外配置的 scrypt 哈希。
    local_dev_username: str | None = None
    local_dev_password_hash: str | None = field(default=None, repr=False)
    #: 非空时启用独立统一 API；仅接受已准备的本机 scratch 库、桶与固定镜像 ID。
    unified_scratch_image_id: str | None = None
    unified_scratch_frozen_image_id: str | None = None
    unified_scratch_advanced_image_id: str | None = None
    unified_scratch_netlist_retry_from_image_id: str | None = None
    #: 游标签名密钥；repr 关闭，避免日志/异常上下文带出密钥字节。
    ide_cursor_key: bytes | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        for label, image_id in (
            ("冻结仿真", self.unified_scratch_frozen_image_id),
            ("五阶段 EDA", self.unified_scratch_advanced_image_id),
        ):
            if image_id is not None and (self.unified_scratch_image_id is None or
                                         re.fullmatch(r"sha256:[a-f0-9]{64}", image_id) is None):
                raise ConfigurationError(f"{label}仅接受独立统一环境中的完整 Docker 镜像 ID")
        if (previous := self.unified_scratch_netlist_retry_from_image_id) is not None and (
            self.unified_scratch_advanced_image_id in (None, previous)
            or re.fullmatch(r"sha256:[a-f0-9]{64}", previous) is None
        ):
            raise ConfigurationError("原理图重试迁移需要两个不同的固定镜像 ID")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> EnterpriseSettings:
        source = os.environ if env is None else env
        mode = (source.get(MODE_ENV) or ENTERPRISE_MODE).strip().lower()
        if mode != ENTERPRISE_MODE:
            raise ConfigurationError(
                f"{MODE_ENV} 只接受 {ENTERPRISE_MODE}", value=mode
            )
        raw_ttl = (source.get(SESSION_TTL_ENV) or "").strip()
        if not raw_ttl:
            ttl = DEFAULT_SESSION_TTL_S
        elif not raw_ttl.isdigit() or not 300 <= int(raw_ttl) <= MAX_SESSION_TTL_S:
            raise ConfigurationError(
                f"{SESSION_TTL_ENV} 必须是 300..{MAX_SESSION_TTL_S} 的整数",
                env=SESSION_TTL_ENV,
                value=raw_ttl,
            )
        else:
            ttl = int(raw_ttl)
        return cls(
            artifacts_root=Path(source.get(ARTIFACTS_DIR_ENV) or DEFAULT_ARTIFACTS_ROOT),
            storage=StorageSettings.from_env(source),
            session_ttl_s=ttl,
            allow_private_break_glass=_flag(source.get(BREAK_GLASS_ENV)),
            legacy_api=_flag(source.get(LEGACY_API_ENV)),
            auth_mode=parse_auth_mode(source.get(AUTH_MODE_ENV)),
            local_dev_username=(source.get(USERNAME_ENV) or "").strip() or None,
            local_dev_password_hash=(source.get(PASSWORD_HASH_ENV) or "").strip() or None,
            unified_scratch_image_id=(source.get(UNIFIED_SCRATCH_IMAGE_ID_ENV) or "").strip() or None,
            unified_scratch_frozen_image_id=(source.get(UNIFIED_SCRATCH_FROZEN_IMAGE_ID_ENV) or "").strip() or None,
            unified_scratch_advanced_image_id=(source.get(UNIFIED_SCRATCH_ADVANCED_IMAGE_ID_ENV) or "").strip() or None,
            unified_scratch_netlist_retry_from_image_id=(
                source.get("CDA_UNIFIED_SCRATCH_NETLIST_RETRY_FROM_IMAGE_ID") or "").strip() or None,
            ide_cursor_key=_parse_cursor_key(source.get(IDE_CURSOR_KEY_ENV)),
        )


__all__ = [
    "ARTIFACTS_DIR_ENV",
    "BREAK_GLASS_ENV",
    "ENTERPRISE_MODE",
    "EnterpriseSettings",
    "IDE_CURSOR_KEY_ENV",
    "LEGACY_API_ENV",
    "MODE_ENV",
    "PASSWORD_HASH_ENV",
    "REPO_ROOT",
    "SESSION_TTL_ENV",
    "UNIFIED_SCRATCH_ADVANCED_IMAGE_ID_ENV",
    "UNIFIED_SCRATCH_FROZEN_IMAGE_ID_ENV",
    "UNIFIED_SCRATCH_IMAGE_ID_ENV",
    "USERNAME_ENV",
]
