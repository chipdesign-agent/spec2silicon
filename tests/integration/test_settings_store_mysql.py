"""真实 MySQL ``platform_settings`` 的集成契约（阶段 7）。

仅显式 ``storage_docker`` 运行；helper 强制 test profile，schema 或服务不可用抛
``InfrastructureFault``（退出码 69），不会 skip。每个用例使用唯一租户，结束时只
删除自己写入的行；轮换用例先清理本模块遗留租户（前缀 ``it-settings-``）。
"""

from __future__ import annotations

import secrets
import uuid

import pytest

from app.errors import ConfigurationError, StorageBackendError
from app.settings.crypto import SecretBox
from app.settings.store import SettingsStore, purpose_for
from tests.support.mysql_env import OpenTestStorage, open_test_storage

pytestmark = pytest.mark.storage_docker

TENANT_PREFIX = "it-settings-"


def _tenant() -> str:
    return TENANT_PREFIX + uuid.uuid4().hex[:12]


def _box() -> SecretBox:
    return SecretBox(secrets.token_bytes(32))


def _purge_tenant(opened: OpenTestStorage, tenant: str) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn, "DELETE FROM platform_settings WHERE tenant_id = %s", (tenant,)
        )


def test_plain_setting_roundtrip_upsert_and_delete(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    store = SettingsStore(opened.platform, box=_box())
    try:
        first = store.put(tenant, "resources.max_cpus", 4, updated_by="admin-1")
        assert first.value == 4
        assert first.revision == 1
        assert first.updated_by == "admin-1"
        assert first.updated_at.tzinfo is not None

        second = store.put(tenant, "resources.max_cpus", 6, updated_by="admin-2")
        assert second.value == 6
        assert second.revision == 2

        loaded = store.get(tenant, "resources.max_cpus")
        assert loaded is not None and loaded.value == 6 and loaded.revision == 2
        assert [item.key for item in store.list(tenant)] == ["resources.max_cpus"]

        assert store.delete(tenant, "resources.max_cpus") is True
        assert store.delete(tenant, "resources.max_cpus") is False
        assert store.get(tenant, "resources.max_cpus") is None
    finally:
        _purge_tenant(opened, tenant)


def test_secret_is_encrypted_and_only_last_four_is_visible(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    box = _box()
    store = SettingsStore(opened.platform, box=box)
    plaintext = "sk-live-abcdefgh1234"
    try:
        record = store.put(tenant, "llm.api_key", plaintext, updated_by="admin-1")
        assert record.is_secret is True
        assert record.value is None
        assert record.describe()["value"] is None
        assert record.hint == "••••1234"
        assert plaintext not in str(record.describe())
        assert store.read(tenant, "llm.api_key") == plaintext

        with opened.platform.connection() as conn:
            row = opened.platform.fetch_one(
                conn,
                "SELECT secret_token, value_json, secret_hint FROM platform_settings "
                "WHERE tenant_id = %s AND owner = '' AND setting_key = 'llm.api_key'",
                (tenant,),
            )
        assert row is not None
        assert row["value_json"] is None
        assert row["secret_hint"] == "••••1234"
        token = str(row["secret_token"])
        assert token.startswith(f"v1.{box.key_id}.")
        assert plaintext not in token

        # 密文绑定租户与键名：换个用途解不开。
        with pytest.raises(ConfigurationError):
            box.decrypt(token, purpose=purpose_for(tenant, "", "connection.api_key"))
        assert box.decrypt(token, purpose=purpose_for(tenant, "", "llm.api_key")) == plaintext
    finally:
        _purge_tenant(opened, tenant)


def test_no_master_key_fails_closed_once_ciphertext_exists(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    try:
        SettingsStore(opened.platform, box=_box()).put(tenant, "llm.api_key", "sk-live-abcdefgh1234")
        keyless = SettingsStore(opened.platform)
        with pytest.raises(ConfigurationError) as excinfo:
            keyless.ensure_key_ready()
        assert excinfo.value.context.get("encrypted_fields", 0) >= 1
        with pytest.raises(ConfigurationError):
            keyless.read(tenant, "llm.api_key")
        # 没有密文的普通设置仍可读，不受主密钥影响。
        plain = SettingsStore(opened.platform).get(tenant, "llm.base_url")
        assert plain is None
    finally:
        _purge_tenant(opened, tenant)


def test_personal_rows_are_isolated_by_owner(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    store = SettingsStore(opened.platform, box=_box())
    try:
        store.put(tenant, "connection.model", "user-one-model", owner="user-1")
        store.put(tenant, "connection.model", "user-two-model", owner="user-2")
        assert store.read(tenant, "connection.model", owner="user-1") == "user-one-model"
        assert store.read(tenant, "connection.model", owner="user-2") == "user-two-model"
        assert store.read(tenant, "connection.model") is None
        assert [item.owner for item in store.list(tenant, owner="user-1")] == ["user-1"]
    finally:
        _purge_tenant(opened, tenant)


def test_rotation_reencrypts_all_rows_and_old_key_stops_working(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    old_box = _box()
    new_box = _box()
    tenant = _tenant()
    # 轮换是全局维护操作：先清掉本模块历史遗留租户，避免旧随机密钥的行阻断验证。
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn,
            "DELETE FROM platform_settings WHERE tenant_id LIKE %s",
            (TENANT_PREFIX + "%",),
        )
    try:
        store = SettingsStore(opened.platform, box=old_box)
        store.put(tenant, "llm.api_key", "sk-live-abcdefgh1234")
        store.put(
            tenant, "connection.api_key", "sk-user-5678", owner="user-1", updated_by="user-1"
        )

        rotated = store.rotate_secrets(new_box)
        assert rotated == 2
        assert store.key_id == new_box.key_id
        assert store.read(tenant, "llm.api_key") == "sk-live-abcdefgh1234"
        assert store.read(tenant, "connection.api_key", owner="user-1") == "sk-user-5678"

        stale = SettingsStore(opened.platform, box=old_box)
        with pytest.raises(ConfigurationError, match="主密钥"):
            stale.read(tenant, "llm.api_key")
    finally:
        _purge_tenant(opened, tenant)


def test_unknown_or_corrupt_rows_fail_closed(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    store = SettingsStore(opened.platform, box=_box())
    try:
        with opened.platform.transaction() as conn:
            opened.platform.execute(
                conn,
                "INSERT INTO platform_settings "
                "(tenant_id, owner, setting_key, value_json, is_secret, revision, updated_at) "
                "VALUES (%s, '', 'legacy.key', '\"x\"', 0, 1, UTC_TIMESTAMP(6))",
                (tenant,),
            )
        with pytest.raises(StorageBackendError, match="未登记的键"):
            store.list(tenant)

        _purge_tenant(opened, tenant)
        with opened.platform.transaction() as conn:
            opened.platform.execute(
                conn,
                "INSERT INTO platform_settings "
                "(tenant_id, owner, setting_key, is_secret, revision, updated_at) "
                "VALUES (%s, '', 'llm.api_key', 1, 1, UTC_TIMESTAMP(6))",
                (tenant,),
            )
        with pytest.raises(StorageBackendError, match="缺少密文载荷"):
            store.list(tenant)

        _purge_tenant(opened, tenant)
        with opened.platform.transaction() as conn:
            opened.platform.execute(
                conn,
                "INSERT INTO platform_settings "
                "(tenant_id, owner, setting_key, value_json, is_secret, revision, updated_at) "
                "VALUES (%s, '', 'llm.api_key', '\"plaintext\"', 0, 1, UTC_TIMESTAMP(6))",
                (tenant,),
            )
        with pytest.raises(StorageBackendError, match="敏感标记与登记不符"):
            store.list(tenant)
    finally:
        _purge_tenant(opened, tenant)
