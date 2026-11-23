"""企业 v3 运行配置（A 批）：只从环境变量读取，不在代码中写死主机与端口。

与 v2 的关系：

* 存储构成继续复用 ``CDA_STORAGE_BACKEND`` / ``CDA_MYSQL_*`` / MinIO 配置；
* 企业模式要求 MySQL 平台库（身份、会话、审计、历史映射），缺失即启动失败；
* ``CDA_PLATFORM_LEGACY_API`` 只用于显式声明是否仍挂载旧 v2 入口，默认关闭。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from app.errors import ConfigurationError
from app.security.auth_mode import AUTH_MODE_ENV, AuthMode, parse_auth_mode
from app.security.session import DEFAULT_SESSION_TTL_S, MAX_SESSION_TTL_S
from app.storage.factory import StorageSettings

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ARTIFACTS_ROOT = REPO_ROOT / "artifacts"

ARTIFACTS_DIR_ENV = "CHIPDESIGN_ARTIFACTS_DIR"
MODE_ENV = "CDA_PLATFORM_MODE"
SESSION_TTL_ENV = "CDA_SESSION_TTL_S"
BREAK_GLASS_ENV = "CDA_PLATFORM_ALLOW_PRIVATE_BREAK_GLASS"
LEGACY_API_ENV = "CDA_PLATFORM_LEGACY_API"

ENTERPRISE_MODE = "enterprise"


def _flag(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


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
        )


__all__ = [
    "ARTIFACTS_DIR_ENV",
    "BREAK_GLASS_ENV",
    "ENTERPRISE_MODE",
    "EnterpriseSettings",
    "LEGACY_API_ENV",
    "MODE_ENV",
    "REPO_ROOT",
    "SESSION_TTL_ENV",
]
