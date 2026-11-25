"""``SettingsStore`` 的护栏单元测试：不连数据库也要守住 fail-closed 口径。

真实读写由 ``tests/integration/test_settings_store_mysql.py`` 覆盖；这里只用桩
数据库证明"非法输入在发起任何 SQL 之前就被拒绝"。
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest

from app.errors import ConfigurationError, InvalidRequestError
from app.persistence.platform_db import PlatformDatabase
from app.settings.crypto import SECRET_KEY_ENV, SecretBox
from app.settings.store import SettingRecord, SettingsStore, purpose_for


class _StubDatabase:
    """最小桩：记录调用次数，任何写入都直接失败。"""

    def __init__(self, secret_rows: list[dict[str, Any]] | None = None) -> None:
        self._secret_rows = list(secret_rows or [])
        self.selects = 0
        self.executions = 0

    def ensure_schema(self) -> None:
        return None

    @contextmanager
    def connection(self, *, autocommit: bool = False) -> Iterator[object]:
        yield object()

    @contextmanager
    def transaction(self) -> Iterator[object]:
        yield object()

    def fetch_all(self, conn: object, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        self.selects += 1
        return list(self._secret_rows)

    def fetch_one(self, conn: object, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        raise AssertionError("单元测试不应读取单行")

    def execute(self, conn: object, sql: str, params: tuple[Any, ...] = ()) -> int:
        self.executions += 1
        raise AssertionError("单元测试不应写入")


def _store(stub: _StubDatabase, box: SecretBox | None = None) -> SettingsStore:
    return SettingsStore(stub, box=box)  # type: ignore[arg-type]


def _secret_row(token: str) -> dict[str, Any]:
    return {
        "tenant_id": "tenant-a",
        "owner": "",
        "setting_key": "llm.api_key",
        "secret_token": token,
    }


def test_unknown_key_is_rejected_before_any_query() -> None:
    stub = _StubDatabase()
    with pytest.raises(InvalidRequestError, match="未知设置项"):
        _store(stub).get("tenant-a", "llm.api_kye")
    with pytest.raises(InvalidRequestError, match="未知设置项"):
        _store(stub).put("tenant-a", "nope.key", "x")
    assert stub.selects == 0 and stub.executions == 0


def test_personal_and_tenant_scopes_do_not_leak_into_each_other() -> None:
    stub = _StubDatabase()
    with pytest.raises(InvalidRequestError, match="个人作用域"):
        _store(stub).put("tenant-a", "connection.api_key", "sk-test-1234")
    with pytest.raises(InvalidRequestError, match="租户作用域"):
        _store(stub).put("tenant-a", "llm.api_key", "sk-test-1234", owner="user-1")
    assert stub.executions == 0


def test_secret_put_without_master_key_fails_closed() -> None:
    stub = _StubDatabase()
    with pytest.raises(ConfigurationError) as excinfo:
        _store(stub).put("tenant-a", "connection.api_key", "sk-test-1234", owner="user-1")
    assert excinfo.value.context.get("env") == SECRET_KEY_ENV
    assert stub.executions == 0


def test_ensure_key_ready_requires_box_when_ciphertext_exists() -> None:
    stub = _StubDatabase([_secret_row("v1.deadbeef.payload")])
    with pytest.raises(ConfigurationError) as excinfo:
        _store(stub).ensure_key_ready()
    assert excinfo.value.context.get("encrypted_fields") == 1


def test_ensure_key_ready_passes_when_nothing_is_encrypted() -> None:
    _store(_StubDatabase()).ensure_key_ready()


def test_rotation_requires_the_old_key() -> None:
    new_box = SecretBox(secrets.token_bytes(32))
    with pytest.raises(ConfigurationError, match=SECRET_KEY_ENV):
        _store(_StubDatabase()).rotate_secrets(new_box)


def test_rotation_aborts_before_writing_when_any_row_is_unreadable() -> None:
    other = SecretBox(secrets.token_bytes(32))
    token = other.encrypt("sk-live-abcdefgh1234", purpose="settings/tenant-a/-/llm.api_key")
    stub = _StubDatabase([_secret_row(token)])
    store = _store(stub, SecretBox(secrets.token_bytes(32)))
    with pytest.raises(ConfigurationError, match="主密钥"):
        store.rotate_secrets(SecretBox(secrets.token_bytes(32)))
    assert stub.executions == 0


def test_secret_records_never_expose_plaintext() -> None:
    record = SettingRecord(
        tenant_id="tenant-a",
        owner="",
        key="llm.api_key",
        is_secret=True,
        value=None,
        hint="••••1234",
        revision=2,
        updated_at=datetime(2026, 11, 25, tzinfo=UTC),
        updated_by="admin",
    )
    payload = record.describe()
    assert payload["value"] is None
    assert payload["hint"] == "••••1234"
    assert payload["section"] == "llm"
    assert payload["revision"] == 2


def test_purpose_binds_tenant_owner_and_key() -> None:
    assert purpose_for("tenant-a", "", "llm.api_key") == "settings/tenant-a/-/llm.api_key"
    assert (
        purpose_for("tenant-a", "user-1", "connection.api_key")
        == "settings/tenant-a/user-1/connection.api_key"
    )


def test_tenant_and_owner_identifiers_are_bounded() -> None:
    stub = _StubDatabase()
    with pytest.raises(InvalidRequestError):
        _store(stub).list("")
    with pytest.raises(InvalidRequestError):
        _store(stub).list("t" * 65)
    with pytest.raises(InvalidRequestError):
        _store(stub).list("tenant-a", owner="u" * 129)
    assert stub.selects == 0
    # 桩只是测试便利；生产构造签名必须仍接受 PlatformDatabase。
    assert PlatformDatabase.__name__ == "PlatformDatabase"
