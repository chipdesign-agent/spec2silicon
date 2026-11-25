"""令牌配额解析（阶段 7）：未配置时的保守默认与非法值 fail-closed。"""

from __future__ import annotations

import pytest

from app.errors import ConfigurationError
from app.settings.token_quota import (
    DEFAULT_QUOTA_PER_USER,
    DEFAULT_RECOVERY_MINUTES,
    QUOTA_KEY,
    RECOVERY_KEY,
    resolve_token_limits,
)


class _Store:
    """只实现 ``read``：配额解析不碰数据库。"""

    def __init__(self, values: dict[str, object]) -> None:
        self._values = values

    def read(self, tenant: str, key: str) -> object:
        assert tenant == "acme"
        return self._values.get(key)


def test_unset_uses_conservative_defaults() -> None:
    limits = resolve_token_limits(_Store({}), "acme")  # type: ignore[arg-type]
    assert limits.quota_per_user == DEFAULT_QUOTA_PER_USER
    assert limits.recovery_minutes == DEFAULT_RECOVERY_MINUTES


def test_tenant_settings_override_defaults() -> None:
    store = _Store({QUOTA_KEY: 3, RECOVERY_KEY: 15})
    limits = resolve_token_limits(store, "acme")  # type: ignore[arg-type]
    assert limits.quota_per_user == 3
    assert limits.recovery_minutes == 15


@pytest.mark.parametrize("value", [True, "5", 0, 1001])
def test_invalid_quota_fails_closed(value: object) -> None:
    store = _Store({QUOTA_KEY: value})
    with pytest.raises(ConfigurationError):
        resolve_token_limits(store, "acme")  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [False, "60", 0, 7 * 24 * 60 + 1])
def test_invalid_recovery_fails_closed(value: object) -> None:
    store = _Store({RECOVERY_KEY: value})
    with pytest.raises(ConfigurationError):
        resolve_token_limits(store, "acme")  # type: ignore[arg-type]
