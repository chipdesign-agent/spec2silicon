"""本地开发令牌（阶段 2）：只存哈希、一次性失效与首启引导规则。"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

import pytest

from app.errors import AuthenticationError, ConfigurationError
from app.security.local_token import (
    BOOTSTRAP_LABEL,
    BOOTSTRAP_TTL_S,
    LocalTokenService,
    MemoryLocalTokenStore,
    looks_like_local_token,
)

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def _service() -> tuple[LocalTokenService, MemoryLocalTokenStore]:
    store = MemoryLocalTokenStore()
    return LocalTokenService(store, clock=lambda: NOW), store


def test_issued_token_is_returned_once_and_only_hashes_are_stored() -> None:
    service, store = _service()
    issued = service.issue("user:local-admin", label="ci", ttl_s=3600)

    assert issued.token.startswith("cda_lt_")
    assert looks_like_local_token(issued.token)
    snapshot = store.snapshot()
    assert len(snapshot) == 1
    stored_hash, record = next(iter(snapshot.items()))
    assert stored_hash.startswith("sha256:")
    assert issued.token not in stored_hash
    assert record.token_id == issued.record.token_id
    # 记录里没有明文字段，序列化也不会带出令牌。
    payload = json.dumps(issued.record.model_dump(mode="json"), default=str)
    assert issued.token not in payload


def test_one_time_token_is_consumed_by_the_first_authentication() -> None:
    service, store = _service()
    issued = service.issue("user:local-admin", one_time=True, ttl_s=3600)

    record = service.authenticate(issued.token)
    assert record.used_at is None  # 返回的是消费前的快照
    stored = store.get(next(iter(store.snapshot())))
    assert stored is not None and stored.used_at is not None

    with pytest.raises(AuthenticationError):
        service.authenticate(issued.token)


def test_non_one_time_token_can_be_reused() -> None:
    service, _ = _service()
    issued = service.issue("service:ci", one_time=False, ttl_s=3600)
    service.authenticate(issued.token)
    service.authenticate(issued.token)


def test_expired_revoked_and_malformed_tokens_are_rejected() -> None:
    service, _ = _service()
    expired = service.issue("user:local-admin", ttl_s=3600)
    later = NOW + timedelta(hours=2)
    with pytest.raises(AuthenticationError):
        service.authenticate(expired.token, now=later)

    revoked = service.issue("user:local-admin", ttl_s=3600)
    assert service.revoke(revoked.record.token_id)
    with pytest.raises(AuthenticationError):
        service.authenticate(revoked.token)
    assert not service.revoke(revoked.record.token_id)

    with pytest.raises(AuthenticationError):
        service.authenticate("cda_lt_short")
    with pytest.raises(AuthenticationError):
        service.authenticate("not-a-local-token")


def test_issue_validates_subject_label_and_ttl() -> None:
    service, _ = _service()
    with pytest.raises(ConfigurationError):
        service.issue("local-admin")
    with pytest.raises(ConfigurationError):
        service.issue("user:local-admin", label="x" * 81)
    with pytest.raises(ConfigurationError):
        service.issue("user:local-admin", ttl_s=60)


def test_bootstrap_is_printed_only_until_it_is_used() -> None:
    service, _ = _service()
    first = service.ensure_bootstrap("user:local-admin")
    assert first is not None
    assert first.record.one_time and first.record.label == BOOTSTRAP_LABEL
    assert first.record.expires_at == NOW + timedelta(seconds=BOOTSTRAP_TTL_S)

    # 未使用：重启不会再签发（终端只显示一次）。
    assert service.ensure_bootstrap("user:local-admin") is None

    service.authenticate(first.token)
    # 已使用：不会把"一次性管理员令牌"变成可重复领取的密码。
    assert service.ensure_bootstrap("user:local-admin") is None


def test_bootstrap_reissues_after_expiry_without_use() -> None:
    store = MemoryLocalTokenStore()
    clock = {"now": NOW}
    service = LocalTokenService(store, clock=lambda: clock["now"])
    first = service.ensure_bootstrap("user:local-admin")
    assert first is not None
    clock["now"] = NOW + timedelta(seconds=BOOTSTRAP_TTL_S + 1)
    second = service.ensure_bootstrap("user:local-admin")
    assert second is not None and second.token != first.token


def test_plaintext_never_enters_logs(caplog: pytest.LogCaptureFixture) -> None:
    service, _ = _service()
    issued = service.issue("user:local-admin", one_time=True, ttl_s=3600)
    with caplog.at_level(logging.DEBUG):
        service.authenticate(issued.token)
        with pytest.raises(AuthenticationError):
            service.authenticate(issued.token)
    assert issued.token not in caplog.text
