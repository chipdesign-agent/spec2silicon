"""鉴权模式（阶段 2）：默认值、解析、回环限制与本地身份常量。"""

from __future__ import annotations

import pytest

from app.api.v3.config import PASSWORD_HASH_ENV, USERNAME_ENV, EnterpriseSettings
from app.errors import ConfigurationError
from app.security.auth_mode import (
    AUTH_MODE_ENV,
    LOCAL_PROJECT,
    LOCAL_SUBJECT_NONE,
    LOCAL_SUBJECT_TOKEN,
    LOCAL_TENANT,
    LOCAL_WORKSPACE_NONE,
    LOCAL_WORKSPACE_TOKEN,
    AuthMode,
    enforce_bind_host,
    is_loopback_host,
    local_subject,
    local_workspace_id,
    parse_auth_mode,
    subject_is_local,
)


def test_default_mode_is_oidc_for_backward_compatibility() -> None:
    assert parse_auth_mode(None) is AuthMode.OIDC
    assert parse_auth_mode("  ") is AuthMode.OIDC
    assert parse_auth_mode("OIDC") is AuthMode.OIDC


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("none", AuthMode.NONE),
        (" LOCAL_TOKEN ", AuthMode.LOCAL_TOKEN),
        ("Oidc", AuthMode.OIDC),
        ("local", AuthMode.LOCAL),
    ],
)
def test_known_modes_parse(raw: str, expected: AuthMode) -> None:
    assert parse_auth_mode(raw) is expected


def test_hyphenated_spelling_is_not_accepted() -> None:
    with pytest.raises(ConfigurationError):
        parse_auth_mode("local-token")


def test_unknown_mode_fails_closed() -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        parse_auth_mode("kerberos")
    assert excinfo.value.code == "CONFIGURATION_ERROR"
    assert excinfo.value.context["env"] == AUTH_MODE_ENV


def test_loopback_detection_accepts_only_real_loopback() -> None:
    for host in ["127.0.0.1", "::1", "[::1]", "localhost", "LOCALHOST"]:
        assert is_loopback_host(host), host
    for host in ["0.0.0.0", "192.168.1.5", "v3", "host.docker.internal", ""]:
        assert not is_loopback_host(host), host


def test_local_token_refuses_to_bind_non_loopback() -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        enforce_bind_host(AuthMode.LOCAL_TOKEN, "0.0.0.0")
    assert excinfo.value.context["host"] == "0.0.0.0"
    # local_token + 回环没问题；其它模式不限制监听地址。
    enforce_bind_host(AuthMode.LOCAL_TOKEN, "127.0.0.1")
    enforce_bind_host(AuthMode.OIDC, "0.0.0.0")
    with pytest.raises(ConfigurationError):
        enforce_bind_host(AuthMode.NONE, "0.0.0.0")
    enforce_bind_host(AuthMode.NONE, "127.0.0.1")


def test_local_identity_constants_are_scope_valid() -> None:
    assert local_subject(AuthMode.NONE) == LOCAL_SUBJECT_NONE
    assert local_subject(AuthMode.LOCAL_TOKEN) == LOCAL_SUBJECT_TOKEN
    assert local_subject(AuthMode.OIDC) is None
    assert local_workspace_id(AuthMode.NONE) == LOCAL_WORKSPACE_NONE
    assert local_workspace_id(AuthMode.LOCAL_TOKEN) == LOCAL_WORKSPACE_TOKEN
    assert local_workspace_id(AuthMode.OIDC) is None
    assert subject_is_local(LOCAL_SUBJECT_NONE)
    assert subject_is_local(LOCAL_SUBJECT_TOKEN)
    assert not subject_is_local("user:someone")
    assert LOCAL_TENANT == "local"
    assert LOCAL_PROJECT == "default"
    # 两种模式不能共用同一个工作区 ID（同一库先后使用时所有者可能不同）。
    assert LOCAL_WORKSPACE_NONE != LOCAL_WORKSPACE_TOKEN


def test_settings_from_env_carries_auth_mode() -> None:
    settings = EnterpriseSettings.from_env({AUTH_MODE_ENV: "none"})
    assert settings.auth_mode is AuthMode.NONE
    assert EnterpriseSettings.from_env({}).auth_mode is AuthMode.OIDC
    with pytest.raises(ConfigurationError):
        EnterpriseSettings.from_env({AUTH_MODE_ENV: "saml"})


def test_settings_from_env_carries_local_credentials_without_exposing_hash() -> None:
    encoded = "scrypt$16384$8$1$" + "00" * 16 + "11" * 32
    settings = EnterpriseSettings.from_env(
        {
            AUTH_MODE_ENV: "local_token",
            USERNAME_ENV: " xtp111 ",
            PASSWORD_HASH_ENV: f" {encoded} ",
        }
    )

    assert settings.auth_mode is AuthMode.LOCAL_TOKEN
    assert settings.local_dev_username == "xtp111"
    assert settings.local_dev_password_hash == encoded
    assert encoded not in repr(settings)


def test_blank_local_credentials_are_treated_as_unconfigured() -> None:
    settings = EnterpriseSettings.from_env({USERNAME_ENV: " ", PASSWORD_HASH_ENV: " "})
    assert settings.local_dev_username is None
    assert settings.local_dev_password_hash is None
