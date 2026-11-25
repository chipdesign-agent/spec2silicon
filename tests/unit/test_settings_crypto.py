"""设置中心密文：轮换、绑定用途、末四位与 fail-closed 的单元测试。"""

from __future__ import annotations

import base64
import secrets

import pytest

from app.errors import ConfigurationError
from app.settings.crypto import (
    SECRET_KEY_ENV,
    SecretBox,
    key_id_for,
    mask_secret,
    parse_key,
    require_box_for_existing,
)


def _key() -> bytes:
    return secrets.token_bytes(32)


def test_encrypt_and_decrypt_roundtrip() -> None:
    box = SecretBox(_key())
    token = box.encrypt("sk-live-abcdefgh1234", purpose="llm.api_key")
    assert token.startswith(f"v1.{box.key_id}.")
    assert "sk-live" not in token
    assert box.decrypt(token, purpose="llm.api_key") == "sk-live-abcdefgh1234"


def test_same_plaintext_gets_different_ciphertext() -> None:
    # 随机 nonce：相同明文不能产生相同密文，否则能看出“两个设置值相同”。
    box = SecretBox(_key())
    first = box.encrypt("same-value-1234", purpose="p")
    second = box.encrypt("same-value-1234", purpose="p")
    assert first != second
    assert box.decrypt(first, purpose="p") == box.decrypt(second, purpose="p")


def test_purpose_is_bound_to_ciphertext() -> None:
    box = SecretBox(_key())
    token = box.encrypt("sk-live-abcdefgh1234", purpose="llm.api_key")
    with pytest.raises(ConfigurationError) as excinfo:
        box.decrypt(token, purpose="backend.api_key")
    assert "校验失败" in str(excinfo.value)


def test_tampered_payload_is_rejected() -> None:
    box = SecretBox(_key())
    token = box.encrypt("sk-live-abcdefgh1234", purpose="p")
    version, key_id, payload = token.split(".")
    raw = bytearray(base64.b64decode(payload))
    raw[-1] ^= 0x01
    broken = f"{version}.{key_id}.{base64.b64encode(bytes(raw)).decode()}"
    with pytest.raises(ConfigurationError):
        box.decrypt(broken, purpose="p")


def test_ciphertext_from_another_key_reports_rotation() -> None:
    old = SecretBox(_key())
    new = SecretBox(_key())
    token = old.encrypt("sk-live-abcdefgh1234", purpose="p")
    with pytest.raises(ConfigurationError) as excinfo:
        new.decrypt(token, purpose="p")
    assert "主密钥" in str(excinfo.value)
    assert excinfo.value.context.get("key_id") == old.key_id


def test_unsupported_version_is_rejected() -> None:
    box = SecretBox(_key())
    token = box.encrypt("value-abcdefgh", purpose="p")
    version, key_id, payload = token.split(".")
    with pytest.raises(ConfigurationError):
        box.decrypt(f"v2.{key_id}.{payload}", purpose="p")


def test_parse_key_accepts_base64_and_hex_only() -> None:
    raw = _key()
    assert parse_key(base64.b64encode(raw).decode()) == raw
    assert parse_key(raw.hex()) == raw
    for bad in ("", "short", "z" * 64, base64.b64encode(b"x" * 31).decode()):
        with pytest.raises(ConfigurationError):
            parse_key(bad)


def test_from_env_is_none_without_key_but_strict_when_set() -> None:
    assert SecretBox.from_env({}) is None
    assert SecretBox.from_env({SECRET_KEY_ENV: "   "}) is None
    with pytest.raises(ConfigurationError):
        SecretBox.from_env({SECRET_KEY_ENV: "not-a-key"})


def test_mask_secret_never_reveals_short_values() -> None:
    assert mask_secret("") == ""
    assert mask_secret("short") == "••••"
    assert mask_secret("abcdefg") == "••••"
    assert mask_secret("sk-live-abcdefgh1234") == "••••1234"


def test_key_id_is_short_and_stable() -> None:
    key = _key()
    first = key_id_for(key)
    assert first == key_id_for(key)
    assert len(first) == 8
    assert all(char in "0123456789abcdef" for char in first)
    assert first != key_id_for(_key())


def test_require_box_fails_closed_when_ciphertext_exists() -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        require_box_for_existing(None, ["v1.aaaaaaaa.payload", None])
    assert excinfo.value.context.get("encrypted_fields") == 1
    # 没有任何密文时允许没有主密钥（设置中心仍可读、只写不加密的明文字段除外）。
    assert require_box_for_existing(None, [None, ""]) is None
