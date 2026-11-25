"""服务令牌配额 → 真实 MySQL（阶段 7）：计数、撤销冷却与设置解析。

只触碰 ``platform_service_tokens`` 与 ``platform_settings``；每个用例使用唯一租户，
结束时只删自己的行。缺少 MySQL 时由 ``open_test_storage`` 抛基础设施错误，不 skip。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.errors import QuotaExceededError
from app.persistence.identity_store import MySQLServiceTokenStore
from app.security.scope import ResourceScope, Role
from app.settings.store import SettingsStore
from app.settings.token_quota import (
    QUOTA_KEY,
    RECOVERY_KEY,
    TokenLimits,
    resolve_token_limits,
)
from tests.support.mysql_env import OpenTestStorage, open_test_storage

pytestmark = pytest.mark.storage_docker

TENANT_PREFIX = "it-tokq-"  # 8 + 10 = 18，小于作用域 ID 上限 24。
SUBJECT = "service:it-tokq"


def _tenant() -> str:
    return TENANT_PREFIX + uuid.uuid4().hex[:10]


def _purge(opened: OpenTestStorage, tenant: str) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn,
            "DELETE FROM platform_service_tokens WHERE tenant_id = %s",
            (tenant,),
        )
        opened.platform.execute(
            conn,
            "DELETE FROM platform_settings WHERE tenant_id = %s",
            (tenant,),
        )


def test_quota_blocks_and_recovery_window_frees_the_slot(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    base = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
    try:
        settings = SettingsStore(opened.platform)
        settings.put(tenant, QUOTA_KEY, 2, updated_by="it")
        settings.put(tenant, RECOVERY_KEY, 60, updated_by="it")
        limits = resolve_token_limits(settings, tenant)
        assert limits == TokenLimits(quota_per_user=2, recovery_minutes=60)

        store = MySQLServiceTokenStore(opened.platform)
        scope = ResourceScope.tenant_scope(tenant)

        def issue(moment: datetime):
            return store.issue(
                subject=SUBJECT,
                scope=scope,
                role=Role.VIEWER,
                quota_per_user=limits.quota_per_user,
                recovery_minutes=limits.recovery_minutes,
                now=moment,
            )

        first = issue(base)
        second = issue(base + timedelta(minutes=1))
        with pytest.raises(QuotaExceededError) as blocked:
            issue(base + timedelta(minutes=2))
        assert blocked.value.context["active"] == 2
        assert blocked.value.context["quota"] == 2

        revoked_at = base + timedelta(minutes=10)
        assert store.revoke(second.record.token_id, now=revoked_at) is True
        # 回收时间内仍占名额：撤销不能立刻腾出配额。
        with pytest.raises(QuotaExceededError):
            issue(revoked_at + timedelta(minutes=30))
        # 过了回收时间后名额恢复；第一个令牌仍在有效期内，只占 1 个。
        third = issue(revoked_at + timedelta(minutes=61))
        assert third.record.subject == SUBJECT
        assert third.record.token_id != first.record.token_id
    finally:
        _purge(opened, tenant)
