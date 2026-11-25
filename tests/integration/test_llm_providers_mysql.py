"""真实 MySQL ``platform_llm_providers`` 与运行期解析的集成契约（阶段 7）。

仅显式 ``storage_docker`` 运行；每个用例使用唯一租户，结束时只删自己的行。
"""

from __future__ import annotations

import secrets
import uuid

import pytest

from app.errors import ConfigurationError, InvalidRequestError
from app.security.llm_endpoint import EndpointPolicy
from app.settings.crypto import SecretBox
from app.settings.providers import (
    ENV_PROVIDER_TENANT,
    ProviderStore,
    purpose_for,
    resolve_llm_config,
)
from app.settings.store import SettingsStore
from tests.support.mysql_env import OpenTestStorage, open_test_storage

pytestmark = pytest.mark.storage_docker

TENANT_PREFIX = "it-providers-"
KEY = "sk-live-abcdefgh1234"


def _tenant() -> str:
    return TENANT_PREFIX + uuid.uuid4().hex[:10]


def _box() -> SecretBox:
    return SecretBox(secrets.token_bytes(32))


def _purge(opened: OpenTestStorage, tenant: str) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn, "DELETE FROM platform_llm_providers WHERE tenant_id = %s", (tenant,)
        )
        opened.platform.execute(
            conn, "DELETE FROM platform_settings WHERE tenant_id = %s", (tenant,)
        )


def test_roundtrip_encrypts_key_and_keeps_it_on_keyless_update(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    box = _box()
    store = ProviderStore(opened.platform, box=box)
    try:
        created = store.put(
            tenant,
            "qwen",
            base_url="https://api.example.com/v1",
            model="model-a",
            api_key=KEY,
            display_name="主模型",
            make_default=True,
            updated_by="admin-1",
        )
        assert created.is_default is True and created.enabled is True
        assert created.hint == "••••1234"
        assert KEY not in str(created.describe())
        assert store.read_api_key(tenant, "qwen") == KEY

        with opened.platform.connection() as conn:
            row = opened.platform.fetch_one(
                conn,
                "SELECT api_key_token, api_key_hint FROM platform_llm_providers "
                "WHERE tenant_id = %s AND provider_id = 'qwen'",
                (tenant,),
            )
        assert row is not None
        token = str(row["api_key_token"])
        assert token.startswith(f"v1.{box.key_id}.") and KEY not in token
        assert row["api_key_hint"] == "••••1234"

        updated = store.put(
            tenant, "qwen", base_url="https://api.example.com/v2", model="model-b"
        )
        assert updated.revision == 2 and updated.model == "model-b"
        assert updated.is_default is True  # 只换端点不应丢掉默认身份
        with opened.platform.connection() as conn:
            again = opened.platform.fetch_one(
                conn,
                "SELECT api_key_token FROM platform_llm_providers "
                "WHERE tenant_id = %s AND provider_id = 'qwen'",
                (tenant,),
            )
        assert str(again["api_key_token"]) == token
        assert store.read_api_key(tenant, "qwen") == KEY

        assert [item.provider_id for item in store.list(tenant)] == ["qwen"]
        assert store.delete(tenant, "qwen") is True
        assert store.delete(tenant, "qwen") is False
        assert store.list(tenant) == ()
    finally:
        _purge(opened, tenant)


def test_default_switch_and_disabled_rows(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    store = ProviderStore(opened.platform, box=_box())
    try:
        store.put(tenant, "alpha", base_url="https://a.example.com/v1", model="a",
                  api_key=KEY, make_default=True)
        store.put(tenant, "beta", base_url="https://b.example.com/v1", model="b", api_key=KEY)
        assert store.default_provider(tenant).provider_id == "alpha"

        switched = store.set_default(tenant, "beta", updated_by="admin-2")
        assert switched.is_default is True
        assert store.default_provider(tenant).provider_id == "beta"
        with opened.platform.connection() as conn:
            rows = opened.platform.fetch_all(
                conn,
                "SELECT provider_id FROM platform_llm_providers "
                "WHERE tenant_id = %s AND is_default = 1",
                (tenant,),
            )
        assert [row["provider_id"] for row in rows] == ["beta"]

        store.set_default(tenant, "alpha", updated_by="admin-3")
        assert store.default_provider(tenant).provider_id == "alpha"

        store.put(tenant, "beta", base_url="https://b.example.com/v1", model="b", enabled=False)
        assert store.default_provider(tenant).provider_id == "alpha"  # 默认已切回 alpha
        assert store.get(tenant, "beta") is not None  # 停用不等于删除
        with pytest.raises(InvalidRequestError, match="停用"):
            store.set_default(tenant, "beta")
    finally:
        _purge(opened, tenant)


def test_resolution_prefers_database_and_budget_from_settings(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    box = _box()
    store = ProviderStore(opened.platform, box=box)
    settings = SettingsStore(opened.platform, box=box)
    try:
        store.put(tenant, "qwen", base_url="https://db.example.com/v1", model="db-model",
                  api_key=KEY, make_default=True)
        settings.put(tenant, "llm.max_calls_per_run", 4, updated_by="admin-1")
        env = {
            "LLM_MODE": "live",
            "LLM_BASE_URL": "https://env.example.com/v1",
            "LLM_MODEL": "env-model",
            "LLM_API_KEY": "env-key",
            ENV_PROVIDER_TENANT: tenant,
        }
        resolved = resolve_llm_config(env, store=store, settings_store=settings)
        assert resolved.from_database is True and resolved.provider_id == "qwen"
        assert resolved.env["LLM_BASE_URL"] == "https://db.example.com/v1"
        assert resolved.env["LLM_MODEL"] == "db-model"
        assert resolved.env["LLM_API_KEY"] == KEY
        assert resolved.max_calls == 4

        # replay 是离线路径：即使库里有配置也不参与解析。
        replay = resolve_llm_config({**env, "LLM_MODE": "replay"}, store=store,
                                    settings_store=settings)
        assert replay.from_database is False
        assert replay.env["LLM_BASE_URL"] == "https://env.example.com/v1"
    finally:
        _purge(opened, tenant)


def test_explicit_selection_overrides_default_and_must_be_enabled(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    store = ProviderStore(opened.platform, box=_box())
    try:
        store.put(tenant, "alpha", base_url="https://a.example.com/v1", model="a",
                  api_key=KEY, make_default=True)
        store.put(tenant, "beta", base_url="https://b.example.com/v1", model="b", api_key=KEY)
        env = {"LLM_MODE": "live", ENV_PROVIDER_TENANT: tenant}
        resolved = resolve_llm_config(env, store=store, provider_id="beta")
        assert resolved.provider_id == "beta" and resolved.env["LLM_MODEL"] == "b"

        store.put(tenant, "beta", base_url="https://b.example.com/v1", model="b", enabled=False)
        with pytest.raises(ConfigurationError, match="停用"):
            resolve_llm_config(env, store=store, provider_id="beta")
    finally:
        _purge(opened, tenant)


def test_missing_master_key_fails_closed_and_rotation_reencrypts(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    old_box, new_box = _box(), _box()
    try:
        ProviderStore(opened.platform, box=old_box).put(
            tenant, "qwen", base_url="https://api.example.com/v1", model="m", api_key=KEY
        )
        keyless = ProviderStore(opened.platform)
        with pytest.raises(ConfigurationError) as excinfo:
            keyless.ensure_key_ready()
        assert excinfo.value.context.get("encrypted_fields", 0) >= 1
        with pytest.raises(ConfigurationError):
            keyless.read_api_key(tenant, "qwen")

        rotating = ProviderStore(opened.platform, box=old_box)
        assert rotating.rotate_secrets(new_box) >= 1
        assert rotating.read_api_key(tenant, "qwen") == KEY
        with pytest.raises(ConfigurationError):
            ProviderStore(opened.platform, box=old_box).read_api_key(tenant, "qwen")
        # 密文用途绑定租户与 provider id。
        with pytest.raises(ConfigurationError):
            new_box.decrypt(
                old_row_token(opened, tenant), purpose=purpose_for(tenant, "other")
            )
    finally:
        _purge(opened, tenant)


def old_row_token(opened: OpenTestStorage, tenant: str) -> str:
    with opened.platform.connection() as conn:
        row = opened.platform.fetch_one(
            conn,
            "SELECT api_key_token FROM platform_llm_providers "
            "WHERE tenant_id = %s AND provider_id = 'qwen'",
            (tenant,),
        )
    assert row is not None
    return str(row["api_key_token"])


def test_private_endpoints_need_explicit_opt_in(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    try:
        strict = ProviderStore(opened.platform, box=_box())
        for url in ("https://10.1.2.3/v1", "http://api.example.com/v1",
                    "https://169.254.169.254/latest"):
            with pytest.raises(InvalidRequestError) as excinfo:
                strict.put(tenant, "qwen", base_url=url, model="m", api_key=KEY)
            assert excinfo.value.context["endpoint"] == url

        permissive = ProviderStore(
            opened.platform, box=_box(), policy=EndpointPolicy(allow_private=True)
        )
        record = permissive.put(tenant, "onprem", base_url="https://10.1.2.3/v1",
                                model="m", api_key=KEY)
        assert record.base_url == "https://10.1.2.3/v1"
    finally:
        _purge(opened, tenant)
