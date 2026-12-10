"""设置目录的单元测试：键名、作用域、类型与硬上限的登记口径。"""

from __future__ import annotations

import pytest

from app.errors import InvalidRequestError
from app.scheduling.models import HARD_RESOURCE_LIMITS, PRESETS
from app.settings.catalog import (
    MAX_SETTABLE_CPUS,
    MAX_SETTABLE_MEMORY_MIB,
    RESOURCE_PROFILE_CHOICES,
    SETTING_SPECS,
    SettingKind,
    SettingScope,
    SettingSection,
    describe_spec,
    require_scope,
    spec_for,
    specs_for_section,
)


def test_every_key_is_unique_and_prefixed_by_section() -> None:
    assert len(SETTING_SPECS) == 24
    for key, spec in SETTING_SPECS.items():
        assert spec.key == key
        assert key.startswith(f"{spec.section.value}.")
    budget = spec_for("llm.max_calls_per_run")
    assert budget.kind is SettingKind.INT and budget.scope is SettingScope.TENANT
    assert (budget.min_value, budget.max_value) == (1, 10000)
    timeout = spec_for("llm.timeout_s")
    assert timeout.kind is SettingKind.INT and timeout.scope is SettingScope.TENANT
    assert (timeout.min_value, timeout.max_value) == (5, 600)
    concurrency = spec_for("llm.max_concurrency")
    assert concurrency.kind is SettingKind.INT and concurrency.scope is SettingScope.TENANT
    assert (concurrency.min_value, concurrency.max_value) == (1, 100)
    retries = spec_for("llm.max_retries")
    assert retries.kind is SettingKind.INT and retries.scope is SettingScope.TENANT
    assert (retries.min_value, retries.max_value) == (0, 10)


def test_only_text_settings_may_be_secret_or_have_choices() -> None:
    for spec in SETTING_SPECS.values():
        if spec.secret or spec.choices:
            assert spec.kind is SettingKind.TEXT, spec.key


def test_each_section_is_addressable_and_ordered() -> None:
    connection = specs_for_section(SettingSection.CONNECTION)
    assert [spec.key for spec in connection] == [
        "connection.base_url",
        "connection.model",
        "connection.api_key",
    ]
    assert all(spec.scope is SettingScope.PERSONAL for spec in connection)
    assert specs_for_section("tokens")
    identity = specs_for_section(SettingSection.IDENTITY)
    assert len(identity) == 7
    assert any(spec.key == "identity.oidc_client_secret" and spec.secret for spec in identity)
    assert any(spec.key == "identity.oidc_token_auth_method" and spec.choices for spec in identity)
    with pytest.raises(InvalidRequestError):
        specs_for_section("audit")


def test_unknown_key_is_rejected() -> None:
    with pytest.raises(InvalidRequestError) as excinfo:
        spec_for("llm.api_kye")
    assert "未知设置项" in str(excinfo.value)


def test_text_normalization_strips_and_rejects_empty() -> None:
    spec = spec_for("llm.model")
    assert spec.normalize("  gpt-4o-mini  ") == "gpt-4o-mini"
    with pytest.raises(InvalidRequestError):
        spec.normalize("   ")
    with pytest.raises(InvalidRequestError):
        spec.normalize(123)
    with pytest.raises(InvalidRequestError):
        spec.normalize("x" * (spec.max_length + 1))


def test_choices_are_enforced() -> None:
    spec = spec_for("backend.default")
    assert spec.normalize("docker") == "docker"
    with pytest.raises(InvalidRequestError) as excinfo:
        spec.normalize("kubernetes")
    assert excinfo.value.context.get("choices") == ["docker", "local"]


def test_bool_does_not_accept_strings_or_numbers() -> None:
    spec = spec_for("backend.allow_local")
    assert spec.normalize(True) is True
    for bad in ("true", 1, 0, None):
        with pytest.raises(InvalidRequestError):
            spec.normalize(bad)


def test_int_rejects_bool_and_out_of_range() -> None:
    spec = spec_for("resources.max_cpus")
    assert spec.normalize(4) == 4
    for bad in (True, "4", 0, MAX_SETTABLE_CPUS + 1):
        with pytest.raises(InvalidRequestError):
            spec.normalize(bad)


def test_resource_caps_match_scheduler_hard_limits() -> None:
    # 设置只能更窄：目录里的绝对上限不能超过调度器的硬上限。
    assert HARD_RESOURCE_LIMITS[0] >= MAX_SETTABLE_CPUS
    assert HARD_RESOURCE_LIMITS[1] >= MAX_SETTABLE_MEMORY_MIB
    # 档位取值必须与调度器预设一致，避免界面写进无法解析的档位名。
    assert set(RESOURCE_PROFILE_CHOICES) == {preset.value for preset in PRESETS}


def test_scope_rules_separate_personal_and_tenant_keys() -> None:
    require_scope(spec_for("connection.api_key"), "user-1")
    require_scope(spec_for("llm.api_key"), "")
    with pytest.raises(InvalidRequestError, match="个人作用域"):
        require_scope(spec_for("connection.api_key"), "")
    with pytest.raises(InvalidRequestError, match="租户作用域"):
        require_scope(spec_for("llm.api_key"), "user-1")


def test_describe_spec_has_no_value_field() -> None:
    payload = describe_spec(spec_for("llm.api_key"))
    assert payload["secret"] is True
    assert payload["section"] == "llm"
    assert "value" not in payload
