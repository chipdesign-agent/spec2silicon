"""服务令牌配额与回收冷却（阶段 7）。

口径：

* 配额是**租户设置**（``tokens.quota_per_user``），按 ``(tenant, subject)`` 统计；
  未配置时用保守默认值，不能让"没写设置"变成无限签发；
* 撤销不会立刻释放名额：``tokens.recovery_minutes`` 内该令牌仍计入占用，
  防止"撤销→立刻重签"绕过审计与追责；
* 设置值只在写入时校验过一次，这里仍做防御性检查：类型或范围异常直接失败，
  不悄悄回落到更宽松的默认值；
* 统计与插入必须在同一事务里完成（见 ``MySQLServiceTokenStore.issue``），
  否则并发签发会超卖。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.errors import ConfigurationError
from app.settings.catalog import spec_for
from app.settings.store import SettingsStore

QUOTA_KEY = "tokens.quota_per_user"
RECOVERY_KEY = "tokens.recovery_minutes"
#: 未配置时的默认：每人每租户 10 个有效令牌，撤销后 60 分钟才恢复名额。
DEFAULT_QUOTA_PER_USER = 10
DEFAULT_RECOVERY_MINUTES = 60


@dataclass(frozen=True)
class TokenLimits:
    """一次签发要用的两个上限；``recovery_minutes=0`` 表示撤销即释放。"""

    quota_per_user: int
    recovery_minutes: int


def resolve_token_limits(store: SettingsStore, tenant: str) -> TokenLimits:
    """读取租户设置里的令牌上限；未配置时用默认值。"""

    quota = _configured_int(store, tenant, QUOTA_KEY, DEFAULT_QUOTA_PER_USER)
    recovery = _configured_int(store, tenant, RECOVERY_KEY, DEFAULT_RECOVERY_MINUTES)
    return TokenLimits(quota_per_user=quota, recovery_minutes=recovery)


def _configured_int(store: SettingsStore, tenant: str, key: str, default: int) -> int:
    spec = spec_for(key)
    raw = store.read(tenant, key)
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ConfigurationError("令牌设置必须是整数", key=key, received=type(raw).__name__)
    if spec.min_value is not None and raw < spec.min_value:
        raise ConfigurationError("令牌设置低于允许下限", key=key, value=raw)
    if spec.max_value is not None and raw > spec.max_value:
        raise ConfigurationError("令牌设置高于允许上限", key=key, value=raw)
    return raw


__all__ = [
    "DEFAULT_QUOTA_PER_USER",
    "DEFAULT_RECOVERY_MINUTES",
    "QUOTA_KEY",
    "RECOVERY_KEY",
    "TokenLimits",
    "resolve_token_limits",
]
