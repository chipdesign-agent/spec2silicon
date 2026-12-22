"""真实 Cookie/CSRF 依赖与内存事务的访问设置回归；不冒充 MySQL 证据。"""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.api.v3.access_settings import NamedToken, ProjectSpaceRequest, register_access_settings_routes
from app.errors import StorageBackendError
from app.security.access_settings import SessionSettings, token_subject
from tests.unit.test_identity_admin_api import api as identity_api_fixture  # noqa: F401


@pytest.fixture
def access_api(request):
    client, service, user, issued = request.getfixturevalue("identity_api_fixture")
    register_access_settings_routes(client.app)
    return client, service, user, issued


def test_personal_list_contains_public_ids_only(access_api):
    client, service, user, issued = access_api
    response = client.get("/api/v3/auth/sessions")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    row = response.json()["items"][0]
    assert row["current"] and row["status"] == "active"
    assert row["session_id"] != issued.record.token_hash[-16:]
    assert issued.record.token_hash not in response.text
    assert issued.csrf_token not in response.text and issued.token not in response.text


def test_unknown_device_and_old_context_are_not_fabricated(access_api):
    client, service, user, issued = access_api
    with service.repository.transaction() as tx:
        old = tx.get("sessions", issued.record.token_hash)
        old.pop("session_id")
        tx.put("sessions", issued.record.token_hash, old)
    first = client.get("/api/v3/auth/sessions").json()["items"][0]
    second = client.get("/api/v3/auth/sessions").json()["items"][0]
    assert first["user_agent"] == ""
    assert first["session_id"] == second["session_id"]


def test_sign_out_others_preserves_current_and_other_users(access_api):
    client, service, user, issued = access_api
    other = service.issue(user, "local")
    peer = service.create_user(user.subject, "peer", "A-peer-password-123")
    peer_session = service.issue(peer, "local")
    response = client.post("/api/v3/auth/sessions/revoke-others", headers={"X-CSRF-Token": issued.csrf_token})
    assert response.status_code == 200 and response.json()["revoked"] == 1
    assert service.sessions.resolve(issued.token).active
    assert service.sessions.resolve(peer_session.token).active
    assert not service.sessions._store.get(other.record.token_hash).active


def test_single_session_revoke_is_subject_scoped_and_idempotent(access_api):
    client, service, user, issued = access_api
    other = service.issue(user, "local")
    peer = service.create_user(user.subject, "peer", "A-peer-password-123")
    peer_session = service.issue(peer, "local")
    own_id = service.context(other.record.token_hash).session_id
    foreign_id = service.context(peer_session.record.token_hash).session_id
    headers = {"X-CSRF-Token": issued.csrf_token}
    assert client.delete("/api/v3/auth/sessions/" + foreign_id, headers=headers).status_code == 404
    assert client.delete("/api/v3/auth/sessions/" + own_id, headers=headers).json()["revoked"] == 1
    assert client.delete("/api/v3/auth/sessions/" + own_id, headers=headers).json()["revoked"] == 0
    assert service.sessions.resolve(peer_session.token).active


def test_current_session_requires_logout_and_csrf(access_api):
    client, service, user, issued = access_api
    public = service.context(issued.record.token_hash).session_id
    assert client.delete("/api/v3/auth/sessions/" + public).status_code == 401
    assert (
        client.delete("/api/v3/auth/sessions/" + public, headers={"X-CSRF-Token": issued.csrf_token}).status_code == 409
    )
    assert service.sessions.resolve(issued.token).active


def test_audit_failure_rolls_back_memory_revoke(access_api, monkeypatch):
    client, service, user, issued = access_api
    other = service.issue(user, "local")
    settings = SessionSettings(client.app.state.enterprise_context)

    def fail(*args, **kwargs):
        raise StorageBackendError("injected audit failure")

    monkeypatch.setattr(service, "audit", fail)
    with pytest.raises(StorageBackendError):
        settings.revoke(user.subject, issued.record.token_hash, others=True)
    assert service.sessions.resolve(other.token).active


def test_personal_pagination_is_signed_and_subject_bound(access_api):
    client, service, user, issued = access_api
    from app.api.v3.deps import CONTEXT_ATTR

    context = getattr(client.app.state, CONTEXT_ATTR)
    setattr(
        client.app.state, CONTEXT_ATTR, replace(context, settings=replace(context.settings, ide_cursor_key=b"x" * 32))
    )
    for _ in range(4):
        service.issue(user, "local")
    first = client.get("/api/v3/auth/sessions?limit=2").json()
    assert first["total"] == 5 and first["has_more"]
    second = client.get("/api/v3/auth/sessions", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert len(second["items"]) == 2
    assert not {row["session_id"] for row in first["items"]} & {row["session_id"] for row in second["items"]}
    assert client.get("/api/v3/auth/sessions", params={"limit": 3, "cursor": first["next_cursor"]}).status_code == 422
    peer = service.create_user(user.subject, "peer", "A-peer-password-123")
    initial = service.issue(peer, "local")
    service.change_password(initial.record.token_hash, "A-peer-password-123", "A-new-peer-password-123")
    peer_session = service.local_login("peer", "A-new-peer-password-123", "127.0.0.1")
    client.cookies.set("cda_session", peer_session.token, path="/api/v3")
    assert client.get("/api/v3/auth/sessions", params={"limit": 2, "cursor": first["next_cursor"]}).status_code == 422


def test_missing_signing_key_is_honest(access_api):
    client, service, user, issued = access_api
    service.issue(user, "local")
    result = client.get("/api/v3/auth/sessions?limit=1").json()
    assert result["total"] == 2 and not result["complete"] and result["next_cursor"] is None
    assert client.get("/api/v3/auth/sessions?cursor=unsigned").status_code >= 400


@pytest.mark.parametrize("name", ["CI Runner", "芯片设计", "Prod/CI", "  CI Runner  "])
def test_token_identity_is_stable_and_legal(name):
    from app.security.scope import SUBJECT_PATTERN

    assert token_subject(name) == token_subject(name)
    assert SUBJECT_PATTERN.fullmatch(token_subject(name))


def test_backup_recognizes_identity_markers_without_exporting_credentials():
    from app.errors import ConfigurationError
    from app.persistence.artifact_index import artifacts_migration
    from app.persistence.identity_schema import IDENTITY_MIGRATIONS
    from app.persistence.model_connection_schema import MODEL_MIGRATIONS
    from app.persistence.platform_db import LEGACY_PLATFORM_MIGRATIONS
    from app.persistence.provision_schema import PROVISION_MIGRATIONS
    from app.persistence.unified_backup import _table_set

    steps = (
        *LEGACY_PLATFORM_MIGRATIONS,
        artifacts_migration("artifacts"),
        *IDENTITY_MIGRATIONS,
        *MODEL_MIGRATIONS,
        *PROVISION_MIGRATIONS,
    )
    markers = {step.name: step.checksum for step in steps}
    tables = _table_set("artifacts", markers)
    assert "platform_legacy_runs" in tables
    assert (
        not {"platform_sessions", "platform_service_tokens", "platform_auth_token_context", "platform_identity_users"}
        & tables
    )
    with pytest.raises(ConfigurationError):
        _table_set("artifacts", markers | {"unknown": "bad"})
    with pytest.raises(ConfigurationError):
        _table_set("artifacts", markers | {IDENTITY_MIGRATIONS[0].name: "bad"})


def test_credentials_change_marks_existing_sessions_unusable(access_api):
    client, service, user, issued = access_api
    service.change_password(issued.record.token_hash, "A-long-test-password-123", "A-changed-password-123")
    rows = SessionSettings(client.app.state.enterprise_context).list(user.subject)
    assert rows and all(row["status"] != "active" for row in rows)


def test_new_token_ttl_and_space_name_validation():
    with pytest.raises(ValidationError):
        NamedToken(name="CI", ttl_s=91 * 86400)
    with pytest.raises(ValidationError):
        ProjectSpaceRequest(tenant="team", display_name="   ")
    assert ProjectSpaceRequest(tenant="team", display_name=" 芯片设计 ").display_name == "芯片设计"
