"""资源档位与全局/硬上限（阶段 5）。

只验证解析与收敛规则：不启动容器、不探测 Docker、不读取真实环境变量
（所有用例显式传入 env 映射，避免宿主 ``EDA_DOCKER_*`` 影响结论）。
"""

from __future__ import annotations

import pytest

from app.errors import ConfigurationError
from app.models.enums import IsolationMode
from app.runtime.isolation import SandboxPlan
from app.runtime.resources import (
    CPUS_ENV,
    CUSTOM_PROFILE,
    DEFAULT_PROFILE,
    HARD_MAX_CPUS,
    HARD_MAX_MEMORY_MIB,
    HARD_MAX_TIMEOUT_S,
    LEGACY_ALIASES,
    MAX_CPUS_ENV,
    MAX_MEMORY_ENV,
    MAX_TIMEOUT_ENV,
    MEMORY_ENV,
    PIDS_ENV,
    PROFILE_ENV,
    TIERS,
    normalize_profile,
    resolve_resources,
)


def test_defaults_to_small_tier_when_nothing_is_configured() -> None:
    resolved = resolve_resources({})
    tier = TIERS[DEFAULT_PROFILE]
    assert DEFAULT_PROFILE == "small"
    assert resolved.profile == "small"
    assert (
        resolved.cpus,
        resolved.memory_mib,
        resolved.pids_limit,
        resolved.timeout_s,
    ) == (tier.cpus, tier.memory_mib, tier.pids_limit, tier.timeout_s)
    assert resolved.clamped_by == ()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("small", "small"),
        ("  MEDIUM  ", "medium"),
        ("large", "large"),
        ("light", "small"),
        ("standard", "medium"),
        ("high_memory", "large"),
    ],
)
def test_profile_names_and_legacy_aliases(raw: str, expected: str) -> None:
    assert normalize_profile(raw) == expected
    assert resolve_resources({PROFILE_ENV: raw}).profile == expected


def test_legacy_aliases_only_point_at_real_tiers() -> None:
    assert set(LEGACY_ALIASES.values()) <= set(TIERS)
    assert not set(LEGACY_ALIASES) & set(TIERS)


@pytest.mark.parametrize("raw", ["huge", "tiny", "large2"])
def test_unknown_profile_is_configuration_error(raw: str) -> None:
    with pytest.raises(ConfigurationError):
        normalize_profile(raw)


def test_docker_overrides_switch_profile_to_custom() -> None:
    resolved = resolve_resources(
        {
            PROFILE_ENV: "small",
            CPUS_ENV: "1.5",
            MEMORY_ENV: "3g",
            PIDS_ENV: "1024",
        }
    )
    assert resolved.profile == CUSTOM_PROFILE == "custom"
    assert resolved.cpus == 1.5
    assert resolved.memory_mib == 3072
    assert resolved.pids_limit == 1024
    # 超时没有覆盖项，仍沿用档位值
    assert resolved.timeout_s == TIERS["small"].timeout_s


def test_memory_suffix_units_are_mebibytes() -> None:
    assert resolve_resources({MEMORY_ENV: "512m"}).memory_mib == 512
    assert resolve_resources({MEMORY_ENV: "1g"}).memory_mib == 1024
    assert resolve_resources({MEMORY_ENV: "16m"}).memory_mib == 16


@pytest.mark.parametrize(
    "payload",
    [
        {MEMORY_ENV: "2gb"},
        {MEMORY_ENV: "2048"},
        {CPUS_ENV: "two"},
        {CPUS_ENV: "0.5.5"},
        {PIDS_ENV: "8"},
        {PIDS_ENV: "70000"},
        {PIDS_ENV: "abc"},
    ],
)
def test_invalid_overrides_are_rejected(payload: dict[str, str]) -> None:
    with pytest.raises(ConfigurationError):
        resolve_resources(payload)


def test_global_limit_wins_over_tier() -> None:
    resolved = resolve_resources(
        {
            PROFILE_ENV: "large",
            MAX_CPUS_ENV: "2",
            MAX_MEMORY_ENV: "4096",
            MAX_TIMEOUT_ENV: "900",
        }
    )
    assert (resolved.cpus, resolved.memory_mib, resolved.timeout_s) == (2.0, 4096, 900)
    assert resolved.clamped_by == ("global_limit",)


def test_global_limit_never_raises_a_smaller_tier() -> None:
    resolved = resolve_resources({PROFILE_ENV: "small", MAX_CPUS_ENV: "4"})
    assert resolved.cpus == TIERS["small"].cpus
    assert resolved.clamped_by == ()


def test_hard_limit_applies_even_without_global_cap() -> None:
    resolved = resolve_resources(
        {PROFILE_ENV: "large", CPUS_ENV: "16", MEMORY_ENV: "64g"}
    )
    assert resolved.cpus == HARD_MAX_CPUS
    assert resolved.memory_mib == HARD_MAX_MEMORY_MIB
    assert resolved.clamped_by == ("hard_limit",)


def test_strictest_limit_of_global_and_hard_wins() -> None:
    # 12 核 → 被全局上限压到 10 → 再被硬上限压到 8；来源按顺序记录
    resolved = resolve_resources({CPUS_ENV: "12", MAX_CPUS_ENV: "10"})
    assert resolved.cpus == HARD_MAX_CPUS
    assert resolved.clamped_by == ("global_limit", "hard_limit")


def test_tiers_never_exceed_hard_limits() -> None:
    # 档位是硬上限的下界来源：即使全局上限配得很宽，也不能突破硬上限
    for tier in TIERS.values():
        assert tier.cpus <= HARD_MAX_CPUS
        assert tier.memory_mib <= HARD_MAX_MEMORY_MIB
        assert 0 < tier.timeout_s <= HARD_MAX_TIMEOUT_S


@pytest.mark.parametrize("payload", [{MAX_CPUS_ENV: "-1"}, {MAX_CPUS_ENV: "x"},
                                     {MAX_MEMORY_ENV: "4096m"}, {MAX_TIMEOUT_ENV: "0"}])
def test_invalid_global_caps_are_rejected(payload: dict[str, str]) -> None:
    with pytest.raises(ConfigurationError):
        resolve_resources(payload)


def test_clamp_timeout_uses_effective_budget() -> None:
    resolved = resolve_resources({MAX_TIMEOUT_ENV: "120"})
    assert resolved.clamp_timeout(600) == 120
    assert resolved.clamp_timeout(30) == 30
    assert resolved.clamp_timeout(0) == 1  # 至少 1 秒，不产生零预算


def test_text_helpers_are_docker_friendly() -> None:
    resolved = resolve_resources({MEMORY_ENV: "2g"})
    assert resolved.memory_text == "2048m"
    assert resolve_resources({}).cpus_text == "1"
    assert resolve_resources({CPUS_ENV: "1.5"}).cpus_text == "1.5"


def test_sandbox_plan_clamps_request_timeout() -> None:
    plan = SandboxPlan(
        requested=IsolationMode.NONE, effective=IsolationMode.NONE, timeout_s=600
    )
    assert plan.clamp_timeout(120) == 120
    assert plan.clamp_timeout(900) == 600
    assert plan.clamp_timeout(0) == 1
    # 没有档位预算时不放大也不报错，直接采用请求值。
    unset = SandboxPlan(requested=IsolationMode.NONE, effective=IsolationMode.NONE)
    assert unset.clamp_timeout(300) == 300


def test_environment_records_actual_values(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.v2 import runner as runner_module

    class _Adapter:
        def __init__(self, _executor: object) -> None:
            pass

        def probe(self):
            class _Probe:
                version = "5.050"

            return _Probe()

    monkeypatch.setattr(runner_module, "VerilatorAdapter", _Adapter)
    plan = SandboxPlan(
        requested=IsolationMode.NONE,
        effective=IsolationMode.NONE,
        resource_profile="small",
        cpus="1",
        memory="2048m",
        pids_limit=256,
        memory_mib=2048,
        timeout_s=600,
        clamped_by=(),
    )
    env = runner_module._environment(object(), plan, timeout_s=900)
    assert env == {
        "resource_profile": "small",
        "cpus": "1",
        "memory_mib": 2048,
        "pids_limit": 256,
        "timeout_s": 600,
        "clamped_by": [],
        "simulator": "verilator",
        "simulator_version": "5.050",
        "image": None,
        "image_tag": None,
        "location": "host-restricted",
    }
