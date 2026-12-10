"""受管容器配额：默认最多同时存在 3 个实例。

历史问题：``docker create`` 按设计不带 ``--rm``（要先取日志/inspect 证据），
执行器又默认不清理，结果每个作业都留下一个 exited 容器，Docker Desktop 里
最终堆积出上百个实例。上限必须在**真正创建之前**生效：先回收已退出的受管
容器，仍达上限就拒绝创建（fail-closed，不静默超发、不做全局 prune）。

所有取值都来自环境变量或显式参数；非法值直接失败，不回落到“更大更宽松”的默认。
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping

from app.errors import ConfigurationError

MAX_CONTAINERS_ENV = "CDA_SANDBOX_MAX_CONTAINERS"
REAP_GRACE_ENV = "CDA_SANDBOX_REAP_GRACE_S"
KEEP_CONTAINERS_ENV = "CDA_SANDBOX_KEEP_CONTAINERS"

#: 默认上限：3 个（用户要求），硬上限防止误配置成"等于没限制"。
DEFAULT_MAX_CONTAINERS = 3
HARD_MAX_CONTAINERS = 32

#: 已退出的容器至少静置这么久才允许自动回收，避免和日志采集/事后取证抢时序。
DEFAULT_REAP_GRACE_S = 60.0
HARD_REAP_GRACE_S = 3600.0

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def resolve_max_containers(environ: Mapping[str, str] | None = None) -> int:
    source = os.environ if environ is None else environ
    raw = (source.get(MAX_CONTAINERS_ENV) or "").strip()
    if not raw:
        return DEFAULT_MAX_CONTAINERS
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(
            f"{MAX_CONTAINERS_ENV} 必须是整数", value=raw
        ) from exc
    if not 1 <= value <= HARD_MAX_CONTAINERS:
        raise ConfigurationError(
            f"{MAX_CONTAINERS_ENV} 超出允许范围 1..{HARD_MAX_CONTAINERS}", value=value
        )
    return value


def resolve_reap_grace_s(environ: Mapping[str, str] | None = None) -> float:
    source = os.environ if environ is None else environ
    raw = (source.get(REAP_GRACE_ENV) or "").strip()
    if not raw:
        return DEFAULT_REAP_GRACE_S
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(
            f"{REAP_GRACE_ENV} 必须是秒数", value=raw
        ) from exc
    if math.isnan(value) or not 0.0 <= value <= HARD_REAP_GRACE_S:
        raise ConfigurationError(
            f"{REAP_GRACE_ENV} 超出允许范围 0..{HARD_REAP_GRACE_S}", value=raw
        )
    return value


def keep_containers(environ: Mapping[str, str] | None = None) -> bool:
    """``CDA_SANDBOX_KEEP_CONTAINERS=1`` 时执行完保留容器（仅调试用）。"""

    source = os.environ if environ is None else environ
    return (source.get(KEEP_CONTAINERS_ENV) or "").strip().lower() in _TRUTHY


__all__ = [
    "DEFAULT_MAX_CONTAINERS",
    "DEFAULT_REAP_GRACE_S",
    "HARD_MAX_CONTAINERS",
    "HARD_REAP_GRACE_S",
    "KEEP_CONTAINERS_ENV",
    "MAX_CONTAINERS_ENV",
    "REAP_GRACE_ENV",
    "keep_containers",
    "resolve_max_containers",
    "resolve_reap_grace_s",
]