"""配额、宿主容量与资源策略（B 批）。

两层职责：

* **静态上限**（:meth:`QuotaStore.limits_for`）：用户 → 工作区 → 项目 → 团队 →
  host 五级上限取交集，与全局硬上限再取 min；每项记录来源，供 422 响应说明
  "是谁把上限压到这里的"。
* **实时占用**（:meth:`QuotaStore.usage`）：只统计 ``platform_resource_leases``
  中未释放的登记租约，**不**把 Docker stats 当配额依据（观测在 C 批）。

租约释放必须等 controller 确认容器与子进程停止（:mod:`app.scheduling.leases`），
过期租约不会在这里被自动忽略：宁可少调度，也不超卖。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.errors import ConfigurationError, InvalidRequestError
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import (
    HARD_RESOURCE_LIMITS,
    QuotaLimits,
    QuotaSnapshot,
    ResourceLimits,
    ResourceRequest,
    ResourceUsage,
    UsageCounters,
)
from app.security.scope import ResourceScope

QUOTA_USER = "user"
QUOTA_WORKSPACE = "workspace"
QUOTA_PROJECT = "project"
QUOTA_TENANT = "tenant"
QUOTA_HOST = "host"
QUOTA_KINDS = frozenset(
    {QUOTA_USER, QUOTA_WORKSPACE, QUOTA_PROJECT, QUOTA_TENANT, QUOTA_HOST}
)

#: 未配置 host 行时的默认容量：显式保守值，不假装已探测宿主。
DEFAULT_HOST_CPUS = 1
DEFAULT_HOST_MEMORY_MIB = 2048


def quota_key(kind: str, key: str) -> str:
    if kind not in QUOTA_KINDS:
        raise InvalidRequestError("未知配额类型", kind=kind)
    return f"{kind}:{key}"


class QuotaStore:
    """``platform_quotas`` / ``platform_hosts`` 的读写与合并。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    # ------------------------------------------------------------------ 配置

    def set_limits(self, kind: str, key: str, limits: QuotaLimits) -> None:
        """写入或更新一层配额；``kind=host`` 使用 :meth:`register_host`。"""

        if kind == QUOTA_HOST:
            raise InvalidRequestError("host 容量请用 register_host")
        if not key or len(key) > 120:
            raise InvalidRequestError("配额键非法", key=key)
        if limits.max_concurrent is None and limits.max_cpus is None and limits.max_memory_mib is None:
            raise InvalidRequestError("配额至少需要一项上限", kind=kind)
        moment = datetime.now(UTC).replace(tzinfo=None)
        sql = (
            "INSERT INTO platform_quotas "
            "(quota_key, kind, max_concurrent, max_cpus, max_memory_mib, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON DUPLICATE KEY UPDATE kind=VALUES(kind), max_concurrent=VALUES(max_concurrent), "
            "max_cpus=VALUES(max_cpus), max_memory_mib=VALUES(max_memory_mib), "
            "updated_at=VALUES(updated_at)"
        )
        with self._db.transaction() as conn:
            self._db.execute(
                conn,
                sql,
                (
                    quota_key(kind, key),
                    kind,
                    # 未配置的维度存 0 表示"不限制"，读取时还原为 None。
                    limits.max_concurrent or 0,
                    limits.max_cpus or 0,
                    limits.max_memory_mib or 0,
                    moment,
                ),
            )

    def register_host(
        self,
        host_id: str,
        *,
        capacity_cpus: int,
        capacity_memory_mib: int,
        reserved_cpus: int = 1,
        reserved_memory_mib: int = 1024,
    ) -> None:
        if not host_id or len(host_id) > 64:
            raise InvalidRequestError("host_id 非法", host_id=host_id)
        if capacity_cpus < 1 or capacity_memory_mib < 512:
            raise InvalidRequestError("host 容量过小", cpus=capacity_cpus, memory_mib=capacity_memory_mib)
        if reserved_cpus >= capacity_cpus or reserved_memory_mib >= capacity_memory_mib:
            raise InvalidRequestError(
                "系统预留必须小于 host 容量",
                reserved_cpus=reserved_cpus,
                reserved_memory_mib=reserved_memory_mib,
            )
        moment = datetime.now(UTC).replace(tzinfo=None)
        sql = (
            "INSERT INTO platform_hosts "
            "(host_id, capacity_cpus, capacity_memory_mib, reserved_cpus, "
            " reserved_memory_mib, updated_at) VALUES (%s, %s, %s, %s, %s, %s) "
            "ON DUPLICATE KEY UPDATE capacity_cpus=VALUES(capacity_cpus), "
            "capacity_memory_mib=VALUES(capacity_memory_mib), "
            "reserved_cpus=VALUES(reserved_cpus), "
            "reserved_memory_mib=VALUES(reserved_memory_mib), updated_at=VALUES(updated_at)"
        )
        with self._db.transaction() as conn:
            self._db.execute(
                conn,
                sql,
                (host_id, capacity_cpus, capacity_memory_mib, reserved_cpus, reserved_memory_mib, moment),
            )

    # ------------------------------------------------------------------ 查询

    def get_limits(self, kind: str, key: str) -> QuotaLimits:
        sql = (
            "SELECT max_concurrent, max_cpus, max_memory_mib FROM platform_quotas "
            "WHERE quota_key = %s"
        )
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, (quota_key(kind, key),))
        if row is None:
            return QuotaLimits()
        return QuotaLimits(
            max_concurrent=int(row["max_concurrent"]) or None,
            max_cpus=int(row["max_cpus"]) or None,
            max_memory_mib=int(row["max_memory_mib"]) or None,
        )

    def host_capacity(self, host_id: str) -> tuple[int, int]:
        """返回 ``(可用 CPU, 可用内存)``，已扣除系统预留；未登记时保守取默认值。"""

        sql = (
            "SELECT capacity_cpus, capacity_memory_mib, reserved_cpus, reserved_memory_mib "
            "FROM platform_hosts WHERE host_id = %s"
        )
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, (host_id,))
        if row is None:
            return (DEFAULT_HOST_CPUS, DEFAULT_HOST_MEMORY_MIB)
        return (
            max(1, int(row["capacity_cpus"]) - int(row["reserved_cpus"])),
            max(512, int(row["capacity_memory_mib"]) - int(row["reserved_memory_mib"])),
        )

    def host_registered(self, host_id: str) -> bool:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn, "SELECT host_id FROM platform_hosts WHERE host_id = %s", (host_id,)
            )
        return row is not None

    def snapshot(self, scope: ResourceScope, subject: str) -> QuotaSnapshot:
        if not scope.executable:
            raise ConfigurationError("配额只对工作区级作用域生效", scope=scope.scope_key)
        return QuotaSnapshot(
            user=self.get_limits(QUOTA_USER, subject),
            workspace=self.get_limits(QUOTA_WORKSPACE, scope.scope_key),
            project=self.get_limits(QUOTA_PROJECT, f"{scope.tenant}/{scope.project}"),
            tenant=self.get_limits(QUOTA_TENANT, scope.tenant),
        )

    def submission_limits(self, scope: ResourceScope, subject: str) -> ResourceLimits:
        """提交时的静态上限：不含 host（提交时还不知道会落到哪台宿主）。"""

        quotas = self.snapshot(scope, subject)
        hard_cpus, hard_memory, hard_timeout = HARD_RESOURCE_LIMITS
        candidates: list[tuple[str, int, str]] = [
            ("cpus", hard_cpus, "hard_limit"),
            ("memory_mib", hard_memory, "hard_limit"),
            ("timeout_s", hard_timeout, "hard_limit"),
        ]
        for level, limits in (
            ("user", quotas.user),
            ("workspace", quotas.workspace),
            ("project", quotas.project),
            ("tenant", quotas.tenant),
        ):
            if limits.max_cpus is not None:
                candidates.append(("cpus", limits.max_cpus, f"quota:{level}"))
            if limits.max_memory_mib is not None:
                candidates.append(("memory_mib", limits.max_memory_mib, f"quota:{level}"))
        return _tightest(candidates)

    def limits_for(
        self, scope: ResourceScope, subject: str, host_id: str
    ) -> ResourceLimits:
        """领取时的实时上限：在提交上限外再叠加 host 容量（已扣系统预留）。"""

        host_cpus, host_memory = self.host_capacity(host_id)
        base = self.submission_limits(scope, subject)
        return _tightest(
            [
                ("cpus", base.max_cpus, base.sources.get("cpus", "quota")),
                ("memory_mib", base.max_memory_mib, base.sources.get("memory_mib", "quota")),
                ("timeout_s", base.max_timeout_s, base.sources.get("timeout_s", "hard_limit")),
                ("cpus", host_cpus, "host_capacity"),
                ("memory_mib", host_memory, "host_capacity"),
            ]
        )

    # ------------------------------------------------------------------ 占用

    def usage(self, scope: ResourceScope, subject: str, host_id: str) -> ResourceUsage:
        if not scope.executable:
            raise ConfigurationError("配额只对工作区级作用域生效", scope=scope.scope_key)
        return ResourceUsage(
            user=self._counters("subject = %s", (subject,)),
            workspace=self._counters("scope_key = %s", (scope.scope_key,)),
            project=self._counters(
                "tenant_id = %s AND project_id = %s",
                (scope.tenant, scope.project),
            ),
            tenant=self._counters("tenant_id = %s", (scope.tenant,)),
            host=self._counters("host_id = %s", (host_id,)),
        )

    def _counters(self, where: str, params: tuple[Any, ...]) -> UsageCounters:
        sql = (
            "SELECT COUNT(*) AS concurrent, COALESCE(SUM(cpus), 0) AS cpus, "
            "       COALESCE(SUM(memory_mib), 0) AS memory_mib "
            "  FROM platform_resource_leases "
            " WHERE released_at IS NULL AND " + where
        )
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, params)
        if row is None:  # pragma: no cover - COUNT 聚合总有行
            return UsageCounters()
        return UsageCounters(
            concurrent=int(row["concurrent"]),
            cpus=int(row["cpus"]),
            memory_mib=int(row["memory_mib"]),
        )


def _tightest(candidates: list[tuple[str, int, str]]) -> ResourceLimits:
    """逐字段取最小值并记录来源；调用方保证每个字段至少有一个候选。"""

    best: dict[str, tuple[int, str]] = {}
    for field, value, source in candidates:
        current = best.get(field)
        if current is None or value < current[0]:
            best[field] = (value, source)
    return ResourceLimits(
        max_cpus=best["cpus"][0],
        max_memory_mib=best["memory_mib"][0],
        max_timeout_s=best["timeout_s"][0],
        sources={field: source for field, (_, source) in best.items()},
    )


def quota_violations(
    quotas: QuotaSnapshot,
    usage: ResourceUsage,
    requested: ResourceRequest,
) -> list[dict[str, Any]]:
    """实时校验：返回**全部**越限项（不只是第一条），便于前端一次说明。"""

    violations: list[dict[str, Any]] = []
    for level in ("user", "workspace", "project", "tenant"):
        limits: QuotaLimits = getattr(quotas, level)
        counters: UsageCounters = getattr(usage, level)
        if limits.max_concurrent is not None and counters.concurrent + 1 > limits.max_concurrent:
            violations.append(
                {
                    "field": "concurrent",
                    "level": level,
                    "current": counters.concurrent,
                    "requested": 1,
                    "limit": limits.max_concurrent,
                }
            )
        if limits.max_cpus is not None and counters.cpus + requested.cpus > limits.max_cpus:
            violations.append(
                {
                    "field": "cpus",
                    "level": level,
                    "current": counters.cpus,
                    "requested": requested.cpus,
                    "limit": limits.max_cpus,
                }
            )
        if (
            limits.max_memory_mib is not None
            and counters.memory_mib + requested.memory_mib > limits.max_memory_mib
        ):
            violations.append(
                {
                    "field": "memory_mib",
                    "level": level,
                    "current": counters.memory_mib,
                    "requested": requested.memory_mib,
                    "limit": limits.max_memory_mib,
                }
            )
    return violations


def available_resources(
    limits: ResourceLimits,
    quotas: QuotaSnapshot,
    usage: ResourceUsage,
) -> dict[str, dict[str, int | str]]:
    """当前**可立即**接受的资源上界；用于"预设不可用"时的 422 说明。"""

    def ceiling(static: int, level_values: list[tuple[str, int | None, int]]) -> tuple[int, str]:
        best, source = static, "static_limit"
        for name, limit, used in level_values:
            if limit is None:
                continue
            headroom = limit - used
            if headroom < best:
                best, source = headroom, f"quota:{name}"
        return best, source

    cpus, cpus_source = ceiling(
        limits.max_cpus,
        [
            ("user", quotas.user.max_cpus, usage.user.cpus),
            ("workspace", quotas.workspace.max_cpus, usage.workspace.cpus),
            ("project", quotas.project.max_cpus, usage.project.cpus),
            ("tenant", quotas.tenant.max_cpus, usage.tenant.cpus),
        ],
    )
    memory, memory_source = ceiling(
        limits.max_memory_mib,
        [
            ("user", quotas.user.max_memory_mib, usage.user.memory_mib),
            ("workspace", quotas.workspace.max_memory_mib, usage.workspace.memory_mib),
            ("project", quotas.project.max_memory_mib, usage.project.memory_mib),
            ("tenant", quotas.tenant.max_memory_mib, usage.tenant.memory_mib),
        ],
    )
    return {
        "cpus": {"max": max(1, cpus), "source": cpus_source},
        "memory_mib": {"max": max(512, memory), "source": memory_source},
        "timeout_s": {"max": limits.max_timeout_s, "source": limits.sources.get("timeout_s", "unknown")},
    }


__all__ = [
    "DEFAULT_HOST_CPUS",
    "DEFAULT_HOST_MEMORY_MIB",
    "QUOTA_HOST",
    "QUOTA_KINDS",
    "QUOTA_PROJECT",
    "QUOTA_TENANT",
    "QUOTA_USER",
    "QUOTA_WORKSPACE",
    "QuotaStore",
    "available_resources",
    "quota_key",
    "quota_violations",
]
