"""分层访问设置的真实隔离 MySQL/API 验证；不读写日常库。"""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.access_settings import ProjectSpaceRequest, register_access_settings_routes
from app.api.v3.auth import register_auth_routes
from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import CONTEXT_ATTR, EnterpriseContext, Identity
from app.errors import ChipDesignError, StorageBackendError
from app.persistence.identity_directory import IdentityRepository
from app.persistence.identity_store import MySQLDirectory, MySQLServiceTokenStore, MySQLSessionStore
from app.persistence.implementation_preferences import project_default
from app.persistence.legacy_store import LegacyRunMap
from app.persistence.space_store import SpaceAdminStore
from app.security.access_settings import ProjectSpaceService
from app.security.auth_mode import AuthMode
from app.security.authorization import Action, AuditEvent, AuditOutcome, AuthorizationService
from app.security.identity_service import IdentityService
from app.security.scope import ResourceScope, Role
from app.security.session import SessionService
from tests.support.unified_mysql import isolated_unified_mysql

pytestmark = pytest.mark.storage_docker


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    with isolated_unified_mysql(tmp_path_factory.mktemp("access-settings")) as storage:
        db = storage.database
        db.apply_identity_schema()
        directory, spaces = MySQLDirectory(db), SpaceAdminStore(db)
        sessions = SessionService(MySQLSessionStore(db))
        authz = AuthorizationService(directory)
        identities = IdentityService(IdentityRepository(db), authz, sessions, spaces=spaces)
        user = identities.bootstrap("operator", "A-long-test-password-123")
        issued = identities.local_login("operator", "A-long-test-password-123", "127.0.0.1")
        spaces.create_tenant("team", "Design team")
        spaces.upsert_membership(user.subject, ResourceScope.tenant_scope("team"), Role.TENANT_ADMIN)
        spaces.create_project("team", "core", "Core")
        scope = spaces.create_workspace("team", "core", "core", user.subject, "Core", bind_owner=True)
        context = EnterpriseContext(
            settings=EnterpriseSettings(auth_mode=AuthMode.LOCAL, ide_cursor_key=b"x" * 32),
            database=db,
            directory=directory,
            spaces=spaces,
            sessions=sessions,
            authz=authz,
            tokens=MySQLServiceTokenStore(db),
            artifacts=storage.artifacts,
            legacy=LegacyRunMap(db),
            oidc=None,
            local_tokens=None,
            identities=identities,
        )
        app = FastAPI()
        setattr(app.state, CONTEXT_ATTR, context)
        register_auth_routes(app)
        register_access_settings_routes(app)

        @app.exception_handler(ChipDesignError)
        async def error(_request, exc):
            return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

        with TestClient(app, base_url="https://chipdesign.test") as client:
            client.cookies.set("cda_session", issued.token, path="/api/v3")
            yield context, client, user, issued, scope


def test_atomic_creation_and_replay(world):
    context, client, user, issued, _ = world
    headers = {"X-CSRF-Token": issued.csrf_token, "Idempotency-Key": "atomic"}
    payload = {"tenant": "team", "display_name": "芯片项目", "visibility": "private"}
    first = client.post("/api/v3/project-spaces", json=payload, headers=headers)
    assert first.status_code == 201, first.text
    scope = first.json()
    assert scope["project"] == scope["workspace"] and len(scope["project"]) <= 24
    assert client.post("/api/v3/project-spaces", json=payload, headers=headers).json() == scope
    assert (
        client.post("/api/v3/project-spaces", json=payload | {"display_name": "Different"}, headers=headers).status_code
        == 409
    )
    target = context.spaces.resolve_workspace(scope["tenant"], scope["project"], scope["workspace"])
    assert context.spaces.membership(user.subject, target).role == Role.DEVELOPER
    with context.database.connection() as conn:
        assert context.database.fetch_one(conn, "SELECT COUNT(*) AS n FROM platform_space_receipts")["n"] == 1
        assert (
            context.database.fetch_one(
                conn, "SELECT display_name FROM platform_workspaces WHERE project_id=%s", (scope["project"],)
            )["display_name"]
            == "芯片项目"
        )


def test_workspace_failure_rolls_back_project_receipt_and_success_audit(world, monkeypatch):
    context, client, _, issued, _ = world

    def fail(*args, **kwargs):
        raise StorageBackendError("injected workspace failure")

    monkeypatch.setattr(context.spaces, "create_workspace", fail)
    response = client.post(
        "/api/v3/project-spaces",
        json={"tenant": "team", "project": "rollback", "display_name": "Rollback"},
        headers={"X-CSRF-Token": issued.csrf_token, "Idempotency-Key": "rollback"},
    )
    assert response.status_code == 503
    with context.database.connection() as conn:
        assert not context.database.fetch_one(conn, "SELECT 1 FROM platform_projects WHERE project_id='rollback'")
        assert not context.database.fetch_one(
            conn, "SELECT 1 FROM platform_space_receipts WHERE response_json LIKE %s", ("%rollback%",)
        )
        assert not context.database.fetch_one(
            conn, "SELECT 1 FROM platform_audit WHERE target_type='project_space' AND target_id='rollback'"
        )


def test_project_creation_pins_operator_default_and_replays(world):
    context, client, _, issued, legacy_scope = world
    headers = {"X-CSRF-Token": issued.csrf_token, "Idempotency-Key": "physical-default"}
    body = {"tenant": "team", "project": "physical-default", "display_name": "Physical default",
            "implementation_flow_id": "asic-orfs"}
    response = client.post("/api/v3/project-spaces", json=body, headers=headers)
    assert response.status_code == 201, response.text
    assert response.json()["implementation_flow_id"] == "asic-orfs"
    assert client.post("/api/v3/project-spaces", json=body, headers=headers).json() == response.json()
    scope = context.spaces.resolve_workspace("team", "physical-default", "physical-default")
    assert project_default(context.database, scope) == "asic-orfs"
    assert project_default(context.database, legacy_scope) is None
    unsupported = client.post(
        "/api/v3/project-spaces", json=body | {"project": "unsupported", "implementation_flow_id": "fpga-vivado"},
        headers=headers | {"Idempotency-Key": "unsupported"},
    )
    assert unsupported.status_code == 422
    with context.database.connection() as conn:
        assert not context.database.fetch_one(conn, "SELECT 1 FROM platform_projects WHERE project_id='unsupported'")


def test_new_tokens_list_scope_metadata_and_secret_boundaries(world):
    context, client, _, issued, scope = world
    root = "/api/v3/workspaces/team/core/core/service-tokens"
    response = client.post(
        root,
        json={"name": "CI automation", "role": "viewer", "ttl_s": 7 * 86400},
        headers={"X-CSRF-Token": issued.csrf_token},
    )
    assert response.status_code == 201, response.text
    secret = response.json()["token"]
    rows = client.get(root).json()["items"]
    assert rows[0]["name"] == "CI automation" and rows[0]["role"] == "viewer"
    assert secret not in json.dumps(rows) and "token_hash" not in json.dumps(rows)
    assert rows[0]["last_used_at"] is None
    context.tokens.authenticate(secret)
    assert client.get(root).json()["items"][0]["last_used_at"]
    assert (
        client.post(
            root, json={"name": "Long", "ttl_s": 91 * 86400}, headers={"X-CSRF-Token": issued.csrf_token}
        ).status_code
        == 422
    )
    assert client.get("/api/v3/workspaces/team/core/missing/service-tokens").status_code == 404


def test_session_query_and_revocation_is_atomic(world, monkeypatch):
    context, client, user, issued, _ = world
    other = context.identities.issue(user, "local")
    page = client.get("/api/v3/auth/sessions").json()
    row = next(row for row in page["items"] if not row["current"])
    assert other.record.token_hash not in json.dumps(page)

    def fail(*args, **kwargs):
        raise StorageBackendError("injected audit failure")

    with monkeypatch.context() as patch:
        patch.setattr(context.identities, "audit", fail)
        response = client.delete(
            "/api/v3/auth/sessions/" + row["session_id"], headers={"X-CSRF-Token": issued.csrf_token}
        )
        assert response.status_code == 503
        assert context.sessions.resolve(other.token).active
    assert (
        client.delete("/api/v3/auth/sessions/" + row["session_id"], headers={"X-CSRF-Token": issued.csrf_token}).json()[
            "revoked"
        ]
        == 1
    )
    assert context.sessions.resolve(issued.token).active


def test_audit_more_than_one_hundred_rows_and_bound_cursor(world):
    context, client, user, _, scope = world
    moment = datetime.now(UTC)
    for i in range(121):
        context.directory.record_audit(
            AuditEvent(
                subject=user.subject,
                action=Action.READ,
                scope=scope,
                outcome=AuditOutcome.ALLOWED,
                target_id=f"pagination-{i}",
                created_at=moment,
            )
        )
    root = "/api/v3/access/audit/workspace"
    filters = {"tenant": "team", "q": "pagination-", "limit": 50}
    first = client.get(root, params=filters)
    assert first.status_code == 200, first.text
    first = first.json()
    assert first["total"] == 121 and first["has_more"]
    second = client.get(root, params=filters | {"cursor": first["next_cursor"]}).json()
    third = client.get(root, params=filters | {"cursor": second["next_cursor"]}).json()
    ids = [row["id"] for page in (first, second, third) for row in page["items"]]
    assert len(ids) == len(set(ids)) == 121
    assert all(row["semantics"] == "authorization_decision" for row in first["items"])
    assert client.get(root, params=filters | {"q": "different", "cursor": first["next_cursor"]}).status_code == 422
    assert client.get(root, params=filters | {"tenant": "other", "cursor": first["next_cursor"]}).status_code == 404


def test_authentication_audit_is_separate_and_filtered(world):
    context, client, user, _, _ = world
    with context.identities.repository.transaction() as tx:
        context.identities.audit(tx, "test_identity", user.subject, target="identity-target")
    response = client.get("/api/v3/access/audit/authentication", params={"q": "identity-target"})
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["semantics"] == "identity_event"


def test_concurrent_identical_create_has_one_receipt(world):
    context, _, user, issued, _ = world
    identity = Identity(principal=context.authz.principal(user.subject, kind=user_kind()), session=issued.record)
    payload = ProjectSpaceRequest(tenant="team", display_name="Concurrent", project="concurrent")

    def create(_):
        return ProjectSpaceService(context).create(identity, payload, "concurrent", "concurrent")

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(create, range(2)))
    assert responses[0] == responses[1]


def user_kind():
    from app.security.identity import PrincipalKind

    return PrincipalKind.USER


def test_legacy_validation_cannot_guess_missing_ownership(world):
    _, client, _, issued, _ = world
    response = client.post(
        "/api/v3/legacy-runs/validate",
        json={"tenant": "team", "project": "core", "workspace": "core", "legacy_run_id": "missing-history"},
        headers={"X-CSRF-Token": issued.csrf_token},
    )
    assert response.status_code == 403


def test_local_developer_device_sessions_do_not_require_enterprise_accounts(world):
    from dataclasses import replace

    from app.security.access_settings import SessionSettings, record_browser
    from app.security.identity import Principal, PrincipalKind

    context, _, _, _, _ = world
    local = replace(context, identities=None, settings=replace(context.settings, auth_mode=AuthMode.LOCAL_TOKEN))
    principal = Principal(subject="user:device-fixture", kind=PrincipalKind.USER, issuer="local")
    current = context.sessions.issue(principal)
    other = context.sessions.issue(principal)
    record_browser(local, current.record.token_hash, "Mozilla/5.0 fixture")
    settings = SessionSettings(local)
    rows = settings.list(principal.subject, current.record.token_hash, limit=50)
    assert len(rows) == 2 and sum(row["current"] for row in rows) == 1
    assert current.record.token_hash not in json.dumps(rows, default=str)
    assert next(row for row in rows if row["current"])["user_agent"] == "Mozilla/5.0 fixture"
    assert settings.revoke(principal.subject, current.record.token_hash, others=True) == 1
    assert context.sessions.resolve(current.token).active
    assert not context.sessions._store.get(other.record.token_hash).active


def test_team_administrator_is_not_required_to_be_an_instance_administrator(world):
    context, client, root, issued, _ = world
    initial = context.identities.create_user(root.subject, "teamadmin", "Initial-team-password-123")
    first = context.identities.issue(initial, "local")
    context.identities.change_password(
        first.record.token_hash, "Initial-team-password-123", "Changed-team-password-123"
    )
    account = context.identities.user(initial.subject)
    login = context.identities.local_login("teamadmin", "Changed-team-password-123", "127.0.0.1")
    context.spaces.upsert_membership(account.subject, ResourceScope.tenant_scope("team"), Role.TENANT_ADMIN)
    assert not account.is_instance_admin
    client.cookies.set("cda_session", login.token, path="/api/v3")
    try:
        response = client.post(
            "/api/v3/project-spaces",
            json={"tenant": "team", "display_name": "Team-owned project"},
            headers={"X-CSRF-Token": login.csrf_token, "Idempotency-Key": "ordinary-team-admin"},
        )
        assert response.status_code == 201, response.text
        assert client.get("/api/v3/access/audit/authentication").status_code == 403
        assert client.get("/api/v3/workspaces/team/core/core/service-tokens").status_code == 404
    finally:
        client.cookies.set("cda_session", issued.token, path="/api/v3")


def test_authentication_disabled_rejects_project_writes(world):
    from dataclasses import replace

    from app.errors import AccessDeniedError

    context, _, user, issued, _ = world
    disabled = replace(context, settings=replace(context.settings, auth_mode=AuthMode.NONE))
    identity = Identity(principal=context.authz.principal(user.subject, kind=user_kind()), session=issued.record)
    with pytest.raises(AccessDeniedError):
        ProjectSpaceService(disabled).create(
            identity, ProjectSpaceRequest(tenant="team", display_name="Disabled"), "none", "none"
        )
