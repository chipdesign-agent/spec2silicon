"""``llm_providers`` 的存储与解析契约（不连 MySQL）。

桩数据库只模拟本模块用到的语句；真实 SQL 语义由
``tests/integration/test_llm_providers_mysql.py`` 在 test profile 上验收。
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest

from app.errors import ConfigurationError, InvalidRequestError, StorageBackendError
from app.settings.crypto import SecretBox, mask_secret
from app.settings.providers import (
    ENV_MAX_CALLS_PER_RUN,
    ENV_PROVIDER,
    ENV_PROVIDER_TENANT,
    ProviderStore,
    purpose_for,
    resolve_llm_config,
)

TENANT = "tenant-a"
UPDATED = datetime(2026, 11, 25, 8, 0, tzinfo=UTC)


def _row(
    provider_id: str,
    *,
    tenant: str = TENANT,
    base_url: str = "https://api.example.com/v1",
    model: str = "model-a",
    token: str = "v1.deadbeef.cGF5bG9hZA==",
    hint: str = "••••1234",
    enabled: bool = True,
    is_default: bool = False,
    revision: int = 1,
) -> dict[str, Any]:
    return {
        "tenant_id": tenant,
        "provider_id": provider_id,
        "display_name": provider_id,
        "base_url": base_url,
        "model": model,
        "api_key_token": token,
        "api_key_hint": hint,
        "enabled": enabled,
        "is_default": is_default,
        "revision": revision,
        "updated_at": UPDATED,
        "updated_by": "",
    }


class _StubDatabase:
    """最小行存储：只实现 ProviderStore 真实会发出的语句形状。"""

    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows: dict[tuple[str, str], dict[str, Any]] = {
            (row["tenant_id"], row["provider_id"]): dict(row) for row in rows or []
        }
        self.statements: list[str] = []

    def ensure_schema(self) -> None:
        return None

    @contextmanager
    def connection(self, *, autocommit: bool = False) -> Iterator[object]:
        yield object()

    @contextmanager
    def transaction(self) -> Iterator[object]:
        yield object()

    def fetch_all(
        self, conn: object, sql: str, params: tuple[Any, ...] = ()
    ) -> list[dict[str, Any]]:
        if "api_key_token IS NOT NULL" in sql:
            return [
                {
                    "tenant_id": row["tenant_id"],
                    "provider_id": row["provider_id"],
                    "api_key_token": row["api_key_token"],
                }
                for _, row in sorted(self.rows.items())
                if row["api_key_token"]
            ]
        tenant = params[0]
        wanted = [
            row
            for (row_tenant, _), row in sorted(self.rows.items())
            if row_tenant == tenant and ("is_default = 1" not in sql or row["is_default"])
        ]
        return [dict(row) for row in wanted]

    def fetch_one(
        self, conn: object, sql: str, params: tuple[Any, ...] = ()
    ) -> dict[str, Any] | None:
        if "tenant_id = %s AND provider_id = %s" not in sql:
            raise AssertionError(f"未知查询：{sql}")
        row = self.rows.get((params[0], params[1]))
        return None if row is None else dict(row)

    def execute(self, conn: object, sql: str, params: tuple[Any, ...] = ()) -> int:
        self.statements.append(sql)
        if sql.startswith("DELETE"):
            return int(self.rows.pop((params[0], params[1]), None) is not None)
        if "SET is_default = 0" in sql:
            cleared = 0
            for key, row in self.rows.items():
                if key[0] == params[0] and key[1] != params[1] and row["is_default"]:
                    row["is_default"] = 0
                    cleared += 1
            return cleared
        if "SET is_default = 1" in sql:
            row = self.rows.get((params[2], params[3]))
            if row is None:
                return 0
            row.update(is_default=1, revision=row["revision"] + 1, updated_by=params[1])
            return 1
        if sql.startswith("INSERT INTO platform_llm_providers"):
            (
                tenant,
                provider_id,
                display_name,
                base_url,
                model,
                token,
                hint,
                enabled,
                is_default,
                _updated_at,
                updated_by,
            ) = params
            existing = self.rows.get((tenant, provider_id))
            revision = 1 if existing is None else existing["revision"] + 1
            self.rows[(tenant, provider_id)] = {
                "tenant_id": tenant,
                "provider_id": provider_id,
                "display_name": display_name,
                "base_url": base_url,
                "model": model,
                "api_key_token": token,
                "api_key_hint": hint,
                "enabled": bool(enabled),
                "is_default": bool(is_default),
                "revision": revision,
                "updated_at": UPDATED,
                "updated_by": updated_by,
            }
            return 1
        raise AssertionError(f"未知语句：{sql}")


def _box() -> SecretBox:
    return SecretBox(secrets.token_bytes(32))


def _store(
    database: _StubDatabase, *, box: SecretBox | None = None
) -> ProviderStore:
    return ProviderStore(database, box=box)  # type: ignore[arg-type]


def test_new_provider_requires_api_key_and_master_key() -> None:
    database = _StubDatabase()
    with pytest.raises(ConfigurationError, match="主密钥"):
        _store(database).put(
            TENANT, "qwen", base_url="https://api.example.com/v1", model="m", api_key="k"
        )
    with pytest.raises(InvalidRequestError, match="必须提供 API Key"):
        _store(database, box=_box()).put(
            TENANT, "qwen", base_url="https://api.example.com/v1", model="m"
        )
    assert database.rows == {}


def test_update_without_key_keeps_ciphertext_and_bumps_revision() -> None:
    box = _box()
    database = _StubDatabase()
    store = _store(database, box=box)
    first = store.put(
        TENANT,
        "qwen",
        base_url="https://api.example.com/v1",
        model="model-a",
        api_key="sk-live-abcdefgh1234",
        updated_by="admin-1",
    )
    assert first.hint == "••••1234" and first.revision == 1 and first.enabled
    token = database.rows[(TENANT, "qwen")]["api_key_token"]
    assert str(token).startswith(f"v1.{box.key_id}.")
    assert "sk-live" not in str(token)
    assert store.read_api_key(TENANT, "qwen") == "sk-live-abcdefgh1234"

    with pytest.raises(InvalidRequestError, match="必须重新配置"):
        store.put(TENANT, "qwen", base_url="https://api.example.com/v2", model="model-b")
    second = store.put(TENANT, "qwen", base_url="https://api.example.com/v1", model="model-b")
    assert second.revision == 2
    assert second.model == "model-b"
    assert database.rows[(TENANT, "qwen")]["api_key_token"] == token
    assert store.read_api_key(TENANT, "qwen") == "sk-live-abcdefgh1234"


def test_only_one_default_and_switching_is_explicit() -> None:
    database = _StubDatabase(
        [
            _row("alpha", is_default=True),
            _row("beta"),
        ]
    )
    store = _store(database, box=_box())
    assert store.default_provider(TENANT) is not None
    assert store.default_provider(TENANT).provider_id == "alpha"

    switched = store.set_default(TENANT, "beta", updated_by="admin-1")
    assert switched.is_default is True and switched.revision == 2
    assert store.default_provider(TENANT).provider_id == "beta"
    assert sum(1 for row in database.rows.values() if row["is_default"]) == 1
    assert any("SET is_default = 0" in sql for sql in database.statements)


def test_disabled_rows_never_resolve_but_are_kept() -> None:
    database = _StubDatabase([_row("alpha", is_default=True, enabled=False)])
    store = _store(database, box=_box())
    assert store.default_provider(TENANT) is None
    assert store.get(TENANT, "alpha") is not None
    with pytest.raises(InvalidRequestError, match="停用"):
        store.set_default(TENANT, "alpha")


def test_endpoint_policy_is_enforced_before_any_write() -> None:
    database = _StubDatabase()
    store = _store(database, box=_box())
    for url in (
        "http://api.example.com/v1",
        "https://10.1.2.3/v1",
        "https://169.254.169.254/latest",
    ):
        with pytest.raises(InvalidRequestError) as excinfo:
            store.put(TENANT, "qwen", base_url=url, model="m", api_key="sk-live-abcdefgh1234")
        assert excinfo.value.context["reason"] == "MODEL_TARGET_DENIED"
        assert url not in str(excinfo.value)
    assert database.rows == {}
    assert database.statements == []


def test_provider_and_tenant_identifiers_are_bounded() -> None:
    store = _store(_StubDatabase(), box=_box())
    with pytest.raises(InvalidRequestError, match="提供方标识"):
        store.get(TENANT, "Bad/Id")
    with pytest.raises(InvalidRequestError, match="提供方标识"):
        store.get(TENANT, "x" * 65)
    with pytest.raises(InvalidRequestError, match="租户标识"):
        store.get("", "qwen")
    with pytest.raises(InvalidRequestError, match="显示名过长"):
        store.put(
            TENANT,
            "qwen",
            base_url="https://api.example.com/v1",
            model="m",
            api_key="sk-live-abcdefgh1234",
            display_name="名" * 121,
        )


def test_corrupt_rows_fail_closed() -> None:
    broken = _row("qwen")
    broken["api_key_token"] = None
    store = _store(_StubDatabase([broken]), box=_box())
    with pytest.raises(StorageBackendError, match="记录不完整"):
        store.get(TENANT, "qwen")
    with pytest.raises(StorageBackendError, match="记录不完整"):
        store.list(TENANT)


def test_two_defaults_are_reported_as_corruption() -> None:
    database = _StubDatabase([_row("alpha", is_default=True), _row("beta", is_default=True)])
    with pytest.raises(StorageBackendError, match="不唯一"):
        _store(database, box=_box()).default_provider(TENANT)


def test_purpose_binds_tenant_and_provider() -> None:
    assert purpose_for("t1", "qwen") == "llm-provider/t1/qwen"
    assert purpose_for("t1", "qwen") != purpose_for("t2", "qwen")
    assert purpose_for("t1", "qwen") != purpose_for("t1", "other")


class _SettingsStub:
    def __init__(self, values: dict[str, object]) -> None:
        self._values = values
        self.reads: list[tuple[str, str]] = []

    def read(self, tenant_id: str, key: str) -> object:
        self.reads.append((tenant_id, key))
        return self._values.get(key)


class _ExplodingStore:
    """replay 路径不允许碰任何存储方法；被调用即失败。"""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"replay 不应访问 ProviderStore.{name}")


def test_resolve_prefers_database_and_keeps_unrelated_variables() -> None:
    box = _box()
    key = "sk-db-abcdefgh5678"
    token = box.encrypt(key, purpose=purpose_for(TENANT, "qwen"))
    database = _StubDatabase(
        [
            _row(
                "qwen",
                base_url="https://db.example.com/v1",
                model="db-model",
                token=token,
                is_default=True,
            )
        ]
    )
    store = _store(database, box=box)
    settings = _SettingsStub({"llm.max_calls_per_run": 5})
    env = {
        "LLM_MODE": "live",
        "LLM_BASE_URL": "https://env.example.com/v1",
        "LLM_MODEL": "env-model",
        "LLM_API_KEY": "env-key",
        "LLM_TIMEOUT_S": "30",
        ENV_PROVIDER_TENANT: TENANT,
    }

    resolved = resolve_llm_config(env, store=store, settings_store=settings)  # type: ignore[arg-type]

    assert resolved.from_database is True
    assert resolved.provider_id == "qwen"
    assert resolved.env["LLM_BASE_URL"] == "https://db.example.com/v1"
    assert resolved.env["LLM_MODEL"] == "db-model"
    assert resolved.env["LLM_API_KEY"] == key
    assert resolved.env["LLM_TIMEOUT_S"] == "30"
    assert resolved.max_calls == 5
    assert settings.reads == [(TENANT, "llm.max_calls_per_run")]
    assert "qwen" in resolved.describe()


def test_explicit_provider_must_exist_and_be_enabled() -> None:
    store = _store(_StubDatabase([_row("alpha", enabled=False)]), box=_box())
    env = {"LLM_MODE": "live", ENV_PROVIDER: "ghost", ENV_PROVIDER_TENANT: TENANT}
    with pytest.raises(ConfigurationError, match="不存在"):
        resolve_llm_config(env, store=store)  # type: ignore[arg-type]
    env[ENV_PROVIDER] = "alpha"
    with pytest.raises(ConfigurationError, match="停用"):
        resolve_llm_config(env, store=store)  # type: ignore[arg-type]


def test_replay_never_reads_the_database_but_keeps_env_budget() -> None:
    resolved = resolve_llm_config(
        {"LLM_MODE": "replay", ENV_MAX_CALLS_PER_RUN: "3"},
        store=_ExplodingStore(),  # type: ignore[arg-type]
    )
    assert resolved.from_database is False
    assert resolved.env["LLM_MODE"] == "replay"
    # 配额来自环境变量（离线可重复）；库里可能改过的配额不参与回放。
    assert resolved.max_calls == 3


def test_env_without_database_is_returned_unchanged() -> None:
    env = {
        "LLM_MODE": "live",
        "LLM_BASE_URL": "https://api.example.com/v1",
        "LLM_MODEL": "m",
        "LLM_API_KEY": "k",
    }
    resolved = resolve_llm_config(env)
    assert resolved.from_database is False
    assert dict(resolved.env) == env
    assert resolved.describe() == "环境变量（.env）"


@pytest.mark.parametrize(("raw", "message"), [("0", ">= 1"), ("-2", ">= 1"), ("lots", "正整数")])
def test_budget_env_is_validated(raw: str, message: str) -> None:
    with pytest.raises(ConfigurationError, match=message):
        resolve_llm_config({"LLM_MODE": "replay", ENV_MAX_CALLS_PER_RUN: raw})


def test_mask_secret_is_the_only_key_projection() -> None:
    record = _store(_StubDatabase([_row("qwen")]), box=_box()).get(TENANT, "qwen")
    assert record is not None
    described = record.describe()
    assert described["api_key_hint"] == mask_secret("sk-live-abcdefgh1234")
    assert "api_key" not in described and "api_key_token" not in described
