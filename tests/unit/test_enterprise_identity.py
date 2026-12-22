"""企业身份、管理员防锁死及配置版本的安全回归。"""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr

from app.errors import AccessDeniedError, AuthenticationError, ConflictError
from app.persistence.identity_directory import MemoryIdentityRepository
from app.persistence.identity_schema import IDENTITY_MIGRATIONS
from app.security.authorization import AuthorizationService
from app.security.identity_config_service import IdentityConfigService, VersionAttemptStore
from app.security.identity_models import OidcDraft
from app.security.identity_service import IdentityService
from app.security.oidc import LoginAttempt, subject_for_claims
from app.security.session import MemorySessionStore, SessionService
from app.settings.crypto import SecretBox


class Directory:
    def bindings_for(self, subject):
        return ()


class Network:
    fingerprint = "unit-network"


@pytest.fixture
def service():
    return IdentityService(MemoryIdentityRepository(), AuthorizationService(Directory()), SessionService(MemorySessionStore()))


@pytest.fixture
def initialized(service):
    user = service.bootstrap("Alice", "A-long-test-password-123")
    session = service.local_login("alice", "A-long-test-password-123", "127.0.0.1")
    return service, user, session


def test_all_issuers_are_namespaced():
    for sub in ("local", "local-admin", "uuid-123", "opaque|id", "a\nb"):
        one = subject_for_claims("https://one.test", sub)
        assert one != subject_for_claims("https://two.test", sub)
        assert one.startswith("user:oidc-")
        assert one != "user:" + sub


def test_append_only_schema():
    migration = IDENTITY_MIGRATIONS[0]
    assert len(migration.layouts) == 12
    assert all("CREATE TABLE IF NOT EXISTS" in sql and "ALTER TABLE" not in sql for sql in migration.statements)


def test_local_session_has_no_engineering_privileges(initialized):
    service, user, session = initialized
    principal, _, context, admin = service.resolve(session.token)
    assert admin and context.method == "local"
    assert principal.bindings == ()
    assert user.password_hash.get_secret_value() not in str(user.public())


def test_bootstrap_cannot_be_repeated(initialized):
    service, _, _ = initialized
    with pytest.raises(ConflictError):
        service.bootstrap("Another", "A-long-test-password-456")


def test_last_local_admin_cannot_be_demoted(initialized):
    service, user, _ = initialized
    with pytest.raises(ConflictError):
        service.update_user(user.subject, user.subject, admin=False)
    assert service.user(user.subject).is_instance_admin


def test_unknown_password_is_rejected(initialized):
    service, _, _ = initialized
    with pytest.raises(AuthenticationError):
        service.local_login("unknown", "A-long-test-password-123", "127.0.0.2")


def test_new_user_is_restricted_until_password_change(initialized):
    service, admin, _ = initialized
    user = service.create_user(admin.subject, "Bob", "A-long-test-password-123")
    session = service.local_login("Bob", "A-long-test-password-123", "127.0.0.2")
    assert service.context(session.record.token_hash).restricted
    service.change_password(session.record.token_hash, "A-long-test-password-123", "A-new-long-password-123")
    with pytest.raises(AuthenticationError):
        service.resolve(session.token)
    assert not service.user(user.subject).must_change_password


def test_external_reserved_name_does_not_claim_local_admin(initialized):
    service, admin, _ = initialized
    oidc = service.external_user("https://idp.test", "local-admin", "OIDC user")
    assert oidc.subject != admin.subject and not oidc.is_instance_admin
    assert service.external_user("https://idp.test", "local-admin", None).subject == oidc.subject


def test_non_admin_cannot_manage_instance(initialized):
    service, admin, _ = initialized
    user = service.create_user(admin.subject, "Bob", "A-long-test-password-123")
    service.change_password(service.local_login("Bob", "A-long-test-password-123", "127.0.0.2").record.token_hash,
                            "A-long-test-password-123", "A-new-long-password-123")
    session = service.local_login("Bob", "A-new-long-password-123", "127.0.0.2")
    with pytest.raises(AccessDeniedError):
        service.require_admin(user.subject, session.record.token_hash)


def configuration(service):
    return IdentityConfigService(service, SecretBox(b"x"*32), Network(), public_base_url="https://chipdesign.test")


def test_save_is_a_draft_not_activation(initialized):
    service, admin, _ = initialized
    config = configuration(service)
    version = config.save(admin.subject, OidcDraft(issuer="https://idp.test", client_id="test", secret_action="replace", client_secret=SecretStr("client-secret-test")), 1)
    assert service.policy().active_version is None
    assert service.policy().draft_version == version.version
    assert "client-secret-test" not in str(version.public())
    assert config.secret(version) == "client-secret-test"
    with pytest.raises(ConflictError):
        config.save(admin.subject, OidcDraft(issuer="https://idp.test", client_id="test"), 1)


def test_cannot_activate_without_real_login_evidence(initialized):
    service, admin, session = initialized
    config = configuration(service)
    version = config.save(admin.subject, OidcDraft(issuer="https://idp.test", client_id="test", token_auth_method="none"), 1)
    with pytest.raises(ConflictError):
        config.transition(admin.subject, session.record.token_hash, "activate", 2, version=version.version, key="activation")
    assert service.policy().active_version is None


def test_attempt_is_atomic_single_use(initialized):
    service, _, _ = initialized
    store = VersionAttemptStore(service, {"version": "v1", "purpose": "test"})
    now = datetime.now(UTC)
    attempt = LoginAttempt(state_hash="sha256:state", nonce="nonce", code_verifier="verifier", return_to="/", expires_at=now+timedelta(minutes=10))
    store.create(attempt)
    assert store.consume(attempt.state_hash, now=now) == attempt
    assert store.consume(attempt.state_hash, now=now) is None
