"""复用持久 MySQL 的 scratch 库；不创建容器/数据库，不触及 main。"""

from __future__ import annotations

import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.errors import AccessDeniedError, ConflictError
from app.persistence.db_profiles import DatabaseProfile
from app.persistence.identity_directory import IdentityRepository
from app.persistence.identity_store import MySQLDirectory, MySQLSessionStore
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.runtime.env import load_env_file
from app.security.authorization import AuthorizationService
from app.security.identity_models import AuthPolicy, IdentityUser, username_key
from app.security.identity_service import IdentityService
from app.security.password_codec import password_hash
from app.security.session import SessionService

pytestmark = pytest.mark.storage_docker


@pytest.fixture
def live_identity():
    source = dict(os.environ)
    load_env_file(Path(__file__).resolve().parents[2] / ".env", env=source)
    settings = PlatformSettings.from_env(source, profile=DatabaseProfile.SCRATCH)
    if not settings or settings.profile is not DatabaseProfile.SCRATCH or settings.database != "cda_scratch":
        pytest.fail("企业身份集成需要显式配置的持久 cda_scratch，不使用替代数据库")
    database = PlatformDatabase(settings)
    database.apply_schema()
    repository = IdentityRepository(database)
    service = IdentityService(repository, AuthorizationService(MySQLDirectory(database)), SessionService(MySQLSessionStore(database)))
    prefix = "it_" + secrets.token_hex(6)
    secret = secrets.token_urlsafe(24)
    user = IdentityUser(subject="user:local-" + secrets.token_hex(16), username=prefix,
                        username_key=username_key(prefix), password_hash=SecretStr(password_hash(secret)),
                        display_name=prefix, is_instance_admin=True)
    with repository.transaction() as tx:
        old = tx.get("policy", "instance", lock=True)
        if old is None:
            tx.put("policy", "instance", AuthPolicy().model_dump(mode="json"), new=True)
        tx.put("users", user.subject, user.stored(), new=True, lookup=user.username_key)
    try:
        yield service, user, secret, prefix
    finally:
        # 只停用本夹具拥有的测试账号，保留审计与历史记录；不用清库或重置迁移。
        with repository.transaction() as tx:
            policy = service.policy(tx, lock=True)
            for value in tx.rows("users", limit=1000):
                if (value.get("username") or "").startswith(prefix):
                    value.update(enabled=False, is_instance_admin=False, credential_version=value["credential_version"] + 1)
                    tx.put("users", value["subject"], value, lookup=value["username_key"])
            if old:
                restored = AuthPolicy.model_validate(old)
                restored.policy_revision = policy.policy_revision + 1
                restored.oidc_epoch = policy.oidc_epoch + 1
                restored.local_epoch = policy.local_epoch + 1
                service.save_policy(tx, restored)
        service.sessions.revoke_all(user.subject)


def test_real_session_and_local_user_persistence(live_identity):
    service, user, secret, _ = live_identity
    issued = service.local_login(user.username, secret, "127.0.0.1")
    principal, record, context, admin = service.resolve(issued.token)
    assert principal.subject == user.subject and admin and context.method == "local"
    assert record.token_hash != issued.token
    with service.repository.transaction() as tx:
        stored = tx.get("sessions", record.token_hash)
        assert stored["subject"] == user.subject
        row = tx.database.fetch_one(tx.connection, "SELECT token_hash FROM platform_sessions WHERE token_hash=%s", (record.token_hash,))
        assert row and row["token_hash"] == record.token_hash
    service.sessions.revoke(issued.token)
    from app.errors import AuthenticationError
    with pytest.raises(AuthenticationError):
        service.resolve(issued.token)


def test_case_insensitive_local_names_have_unique_index(live_identity):
    service, user, _, prefix = live_identity
    service.create_user(user.subject, prefix + "_member", "A-long-test-password-123")
    with pytest.raises(ConflictError):
        service.create_user(user.subject, (prefix + "_member").upper(), "A-long-test-password-123")


def test_parallel_demotion_preserves_last_administrator(live_identity):
    service, user, _, prefix = live_identity
    second = service.create_user(user.subject, prefix + "_admin", "A-long-test-password-123", admin=True)
    # 将夹具第二名管理员从首次改密限制转为可登录，模拟真实改密后的目录状态。
    session = service.local_login(second.username, "A-long-test-password-123", "127.0.0.2")
    service.change_password(session.record.token_hash, "A-long-test-password-123", "A-new-long-password-123")
    with service.repository.transaction() as tx:
        other_admins = [value for value in tx.rows("users", limit=1000) if value["enabled"] and value["is_instance_admin"] and value["subject"] not in {user.subject, second.subject}]
    if other_admins:
        pytest.fail("cda_scratch 有其他活动管理员；不得改变其权限以执行最后管理员测试")
    def demote(subject):
        try:
            service.update_user(user.subject, subject, admin=False)
            return "changed"
        except (ConflictError, AccessDeniedError):
            return "blocked"
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(demote, [user.subject, second.subject]))
    assert sorted(outcomes) == ["blocked", "changed"]
