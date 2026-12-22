"""资源档位与全局上限（阶段 5）。

三层限制，最终取最严：

1. **档位** ``CDA_RESOURCE_PROFILE``：``small`` / ``medium`` / ``large``
   （兼容旧名 ``light`` / ``standard`` / ``high_memory``）；
2. **全局上限** ``CDA_MAX_CPUS`` / ``CDA_MAX_MEMORY_MIB`` / ``CDA_MAX_TIMEOUT_S``；
3. **代码硬上限**（与 ``app.scheduling.models.HARD_RESOURCE_LIMITS`` 同值）。

显式设置 ``EDA_DOCKER_CPUS`` / ``EDA_DOCKER_MEMORY`` / ``EDA_DOCKER_PIDS_LIMIT``
视为运维对档位的覆盖：生效档位记为 ``custom``，但仍受全局与硬上限约束。

本模块只解析数值，不启动容器、不构造 argv；``sandbox`` 侧只消费结果。
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace

from app.errors import ConfigurationError

PROFILE_ENV = "CDA_RESOURCE_PROFILE"
MAX_CPUS_ENV = "CDA_MAX_CPUS"
MAX_MEMORY_ENV = "CDA_MAX_MEMORY_MIB"
MAX_TIMEOUT_ENV = "CDA_MAX_TIMEOUT_S"

CPUS_ENV = "EDA_DOCKER_CPUS"
MEMORY_ENV = "EDA_DOCKER_MEMORY"
PIDS_ENV = "EDA_DOCKER_PIDS_LIMIT"

#: 代码硬上限：任何档位/环境变量都不能突破（与调度侧 ``HARD_RESOURCE_LIMITS`` 一致）。
HARD_MAX_CPUS = 8.0
HARD_MAX_MEMORY_MIB = 24 * 1024 + 512
HARD_MAX_TIMEOUT_S = 3600

_CPUS_PATTERN = re.compile(r"^\d{1,2}(?:\.\d{1,2})?$")
_MEMORY_PATTERN = re.compile(r"^(\d{1,5})([mMgG])$")


@dataclass(frozen=True)
class ResourceTier:
    name: str
    cpus: float
    memory_mib: int
    pids_limit: int
    timeout_s: int


TIERS: dict[str, ResourceTier] = {
    "small": ResourceTier("small", 1.0, 2048, 256, 600),
    "medium": ResourceTier("medium", 2.0, 4096, 512, 1800),
    "large": ResourceTier("large", 4.0, 8192, 1024, 3600),
}

#: 旧名映射：企业调度侧的 ``light/standard/high_memory`` 继续可用，不另立新语义。
LEGACY_ALIASES: dict[str, str] = {
    "light": "small",
    "standard": "medium",
    "high_memory": "large",
}

DEFAULT_PROFILE = "small"
CUSTOM_PROFILE = "custom"


@dataclass(frozen=True)
class ResolvedResources:
    """一次运行实际生效的资源值；写入运行记录的就是这一份。"""

    profile: str
    cpus: float
    memory_mib: int
    pids_limit: int
    timeout_s: int
    #: 命中限制的来源（``global_limit`` / ``hard_limit``），空表示未被裁剪。
    clamped_by: tuple[str, ...] = ()

    @property
    def cpus_text(self) -> str:
        return f"{self.cpus:g}"

    @property
    def memory_text(self) -> str:
        return f"{self.memory_mib}m"

    def clamp_timeout(self, requested_s: float) -> int:
        """把请求超时收敛到本次实际可用预算（至少 1 秒）。"""

        return max(1, min(int(requested_s), self.timeout_s))


def normalize_profile(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    if not value:
        return DEFAULT_PROFILE
    value = LEGACY_ALIASES.get(value, value)
    if value not in TIERS:
        raise ConfigurationError(
            f"{PROFILE_ENV} 只接受 {' / '.join(TIERS)}"
            f"（兼容 {' / '.join(LEGACY_ALIASES)}）",
            env=PROFILE_ENV,
            value=raw,
        )
    return value


def _optional_float(key: str, env: Mapping[str, str]) -> float | None:
    raw = (env.get(key) or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{key} 必须是数字", env=key, value=raw) from exc
    if value <= 0:
        raise ConfigurationError(f"{key} 必须为正数", env=key, value=raw)
    return value


def _optional_int(key: str, env: Mapping[str, str]) -> int | None:
    raw = (env.get(key) or "").strip()
    if not raw:
        return None
    if not raw.isdigit():
        raise ConfigurationError(f"{key} 必须是整数", env=key, value=raw)
    value = int(raw)
    if value <= 0:
        raise ConfigurationError(f"{key} 必须为正整数", env=key, value=raw)
    return value


def _parse_memory(raw: str) -> int:
    match = _MEMORY_PATTERN.match(raw.strip())
    if match is None:
        raise ConfigurationError(
            f"{MEMORY_ENV} 必须形如 2g / 512m", env=MEMORY_ENV, value=raw
        )
    amount, unit = int(match.group(1)), match.group(2).lower()
    return amount * 1024 if unit == "g" else amount


def _docker_overrides(env: Mapping[str, str]) -> dict[str, object]:
    overrides: dict[str, object] = {}
    raw_cpus = (env.get(CPUS_ENV) or "").strip()
    if raw_cpus:
        if not _CPUS_PATTERN.match(raw_cpus):
            raise ConfigurationError(
                f"{CPUS_ENV} 必须是数字（如 1 或 1.5）", env=CPUS_ENV, value=raw_cpus
            )
        overrides["cpus"] = float(raw_cpus)
    raw_memory = (env.get(MEMORY_ENV) or "").strip()
    if raw_memory:
        overrides["memory_mib"] = _parse_memory(raw_memory)
    raw_pids = (env.get(PIDS_ENV) or "").strip()
    if raw_pids:
        if not raw_pids.isdigit() or not 16 <= int(raw_pids) <= 65536:
            raise ConfigurationError(
                f"{PIDS_ENV} 必须是 16..65536 的整数", env=PIDS_ENV, value=raw_pids
            )
        overrides["pids_limit"] = int(raw_pids)
    return overrides


def resolve_resources(env: Mapping[str, str] | None = None) -> ResolvedResources:
    """解析档位 + 覆盖 + 全局/硬上限，返回本次运行实际生效值。"""

    source = os.environ if env is None else env
    profile = normalize_profile(source.get(PROFILE_ENV))
    tier = TIERS[profile]
    overrides = _docker_overrides(source)
    if overrides:
        profile = CUSTOM_PROFILE
    resolved = ResolvedResources(
        profile=profile,
        cpus=float(overrides.get("cpus", tier.cpus)),
        memory_mib=int(overrides.get("memory_mib", tier.memory_mib)),
        pids_limit=int(overrides.get("pids_limit", tier.pids_limit)),
        timeout_s=tier.timeout_s,
    )

    clamped_by: list[str] = []
    global_cpus = _optional_float(MAX_CPUS_ENV, source)
    global_memory = _optional_int(MAX_MEMORY_ENV, source)
    global_timeout = _optional_int(MAX_TIMEOUT_ENV, source)

    if global_cpus is not None and resolved.cpus > global_cpus:
        resolved = replace(resolved, cpus=global_cpus)
        clamped_by.append("global_limit")
    if global_memory is not None and resolved.memory_mib > global_memory:
        resolved = replace(resolved, memory_mib=global_memory)
        clamped_by.append("global_limit")
    if global_timeout is not None and resolved.timeout_s > global_timeout:
        resolved = replace(resolved, timeout_s=global_timeout)
        clamped_by.append("global_limit")

    if resolved.cpus > HARD_MAX_CPUS:
        resolved = replace(resolved, cpus=HARD_MAX_CPUS)
        clamped_by.append("hard_limit")
    if resolved.memory_mib > HARD_MAX_MEMORY_MIB:
        resolved = replace(resolved, memory_mib=HARD_MAX_MEMORY_MIB)
        clamped_by.append("hard_limit")
    if resolved.timeout_s > HARD_MAX_TIMEOUT_S:
        resolved = replace(resolved, timeout_s=HARD_MAX_TIMEOUT_S)
        clamped_by.append("hard_limit")

    return replace(resolved, clamped_by=tuple(dict.fromkeys(clamped_by)))


__all__ = [
    "CPUS_ENV",
    "CUSTOM_PROFILE",
    "DEFAULT_PROFILE",
    "HARD_MAX_CPUS",
    "HARD_MAX_MEMORY_MIB",
    "HARD_MAX_TIMEOUT_S",
    "LEGACY_ALIASES",
    "MAX_CPUS_ENV",
    "MAX_MEMORY_ENV",
    "MAX_TIMEOUT_ENV",
    "MEMORY_ENV",
    "PIDS_ENV",
    "PROFILE_ENV",
    "ResolvedResources",
    "ResourceTier",
    "TIERS",
    "normalize_profile",
    "resolve_resources",
]
