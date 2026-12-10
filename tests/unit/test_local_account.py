"""本地开发者账户：scrypt 参数白名单、统一失败语义与凭据不入库。"""

from __future__ import annotations

import pytest

from app.errors import AuthenticationError, ConfigurationError
from app.security.local_account import (
    PASSWORD_HASH_ENV,
    USERNAME_ENV,
    LocalDeveloperAccount,
    hash_password,
)

FIXTURE_PASSWORD = "unit-test-password"


@pytest.fixture(scope="module")
def encoded_password() -> str:
    return hash_password(FIXTURE_PASSWORD)


def test_hash_is_salted_and_never_contains_the_password(encoded_password: str) -> None:
    again = hash_password(FIXTURE_PASSWORD)

    assert encoded_password.startswith("scrypt$16384$8$1$")
    assert encoded_password != again
    assert FIXTURE_PASSWORD not in encoded_password


def test_correct_credentials_authenticate_and_wrong_credentials_are_uniform(
    encoded_password: str,
) -> None:
    account = LocalDeveloperAccount("xtp111", encoded_password)

    account.authenticate(" xtp111 ", FIXTURE_PASSWORD)
    assert account.username == "xtp111"
    assert account.subject == "user:local-admin"

    for username, password in (
        ("xtp111", "wrong"),
        ("missing-user", FIXTURE_PASSWORD),
        ("missing-user", "wrong"),
    ):
        with pytest.raises(AuthenticationError) as excinfo:
            account.authenticate(username, password)
        assert str(excinfo.value) == "[AUTHENTICATION_REQUIRED] 用户名或密码错误"


@pytest.mark.parametrize("username", ["", "_alice", "-alice", "a/b", "a" * 65])
def test_invalid_usernames_fail_closed(username: str, encoded_password: str) -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        LocalDeveloperAccount(username, encoded_password)
    assert excinfo.value.context["env"] == USERNAME_ENV


@pytest.mark.parametrize(
    "password_hash",
    [
        "",
        "plain-text",
        "scrypt$1024$8$1$" + "00" * 16 + "11" * 32,
        "scrypt$16384$4$1$" + "00" * 16 + "11" * 32,
        "scrypt$16384$8$2$" + "00" * 16 + "11" * 32,
        "scrypt$16384$8$1$" + "00" * 15 + "11" * 32,
        "scrypt$16384$8$1$" + "00" * 16 + "11" * 31,
        "scrypt$16384$8$1$not-hex$" + "11" * 32,
    ],
)
def test_malformed_or_non_whitelisted_hashes_are_rejected(password_hash: str) -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        LocalDeveloperAccount("xtp111", password_hash)
    assert excinfo.value.context["env"] == PASSWORD_HASH_ENV


def test_password_hash_is_not_exposed_by_object_representation(encoded_password: str) -> None:
    account = LocalDeveloperAccount("xtp111", encoded_password)

    assert encoded_password not in repr(account)
    assert FIXTURE_PASSWORD not in repr(account)


def test_empty_and_oversized_passwords_cannot_be_hashed() -> None:
    with pytest.raises(ValueError):
        hash_password("")
    with pytest.raises(ValueError):
        hash_password("界" * 342)
