"""Authorization and concurrency checks against a disposable database only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import json
from threading import Barrier, Event
from types import SimpleNamespace

import pytest

from app.api.v3.app import _spaces
from app.errors import AccessDeniedError, AuthenticationError, ConfigurationError, ConflictError, StorageBackendError
from app.models.run_record import RunRecord
from app.persistence.identity_directory import IdentityTransaction
from app.persistence.identity_store import MySQLDirectory, MySQLServiceTokenStore
from app.persistence.legacy_store import LegacyRunMap
from app.persistence.run_store import MySqlRunStore
from app.persistence.space_store import SpaceAdminStore
from app.persistence.unified_backup import _encode
from app.security.auth_mode import AuthMode
from app.security.authorization import WorkspaceVisibility
from app.security.execution_authorization import ExecutionAuthorizationGate, experiment_delegation
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.identity_config_service import IdentityConfigService
from app.security.identity_models import IdentityUser
from app.security.membership_service import MembershipService
from app.security.scope import ResourceScope, Role
from app.storage.artifact_store import sha256_of
from tests.support.unified_mysql import isolated_unified_mysql

pytestmark = pytest.mark.storage_docker
OWNER = Principal(subject="user:owner", kind=PrincipalKind.USER)
PEER = Principal(subject="user:peer", kind=PrincipalKind.USER)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    with isolated_unified_mysql(tmp_path_factory.mktemp("p0-access")) as storage:
        db = storage.database
        spaces = SpaceAdminStore(db)
        spaces.create_tenant("team", "team")
        spaces.create_project("team", "core", "core")
        scope = spaces.create_workspace("team", "core", "rtl", OWNER.subject, "rtl",
                                        WorkspaceVisibility.SHARED, bind_owner=True)
        with db.transaction() as conn:
            tx = IdentityTransaction(db, conn)
            for actor in (OWNER, PEER):
                tx.put("users", actor.subject, IdentityUser(subject=actor.subject).stored(), new=True)
        yield db, spaces, scope, MembershipService(db, AuthMode.LOCAL, enterprise=True)


@pytest.mark.parametrize("level", ["tenant", "project"])
def test_concurrent_demotion_keeps_direct_administrator(world, level):
    db, spaces, _, changes = world
    tenant = f"race-{level}"
    spaces.create_tenant(tenant, tenant)
    scope, role = ResourceScope.tenant_scope(tenant), Role.TENANT_ADMIN
    if level == "project":
        spaces.create_project(tenant, "p", "p")
        scope, role = ResourceScope.project_scope(tenant, "p"), Role.PROJECT_ADMIN
    for actor in (OWNER, PEER):
        spaces.upsert_membership(actor.subject, scope, role)
    barrier = Barrier(2)

    def demote(actor):
        barrier.wait(timeout=10)
        try:
            changes.change(actor, scope, actor.subject, Role.VIEWER, "demote")
        except ConflictError:
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(demote, (OWNER, PEER))) == [False, True]
    assert sum(item.role == role for item in spaces.list_members(scope)) == 1


def test_no_target_probe_or_source_takeover(world):
    db, spaces, scope, changes = world
    subject = "user:group"
    spaces.replace_idp_bindings(subject, [RoleBinding(scope=scope, role=Role.DEVELOPER)])
    assert MySQLDirectory(db).bindings_for(subject)[0].role == Role.VIEWER
    for target in (subject, "user:absent"):
        with pytest.raises(AccessDeniedError):
            changes.change(PEER, scope, target, None, "probe")
    for role in (Role.DEVELOPER, None):
        with pytest.raises(ConflictError):
            changes.change(OWNER, scope, subject, role, "source")
    spaces.replace_idp_bindings(subject, [])
    assert spaces.membership(subject, scope) is None
    changes.change(OWNER, scope, subject, Role.DEVELOPER, "manual")
    spaces.replace_idp_bindings(subject, [RoleBinding(scope=scope, role=Role.VIEWER)])
    assert spaces.membership(subject, scope).role == Role.DEVELOPER


def test_mapping_publish_checks_actor_and_workspace(world):
    db, _, scope, _ = world
    grant = dict(tenant=scope.tenant, project=scope.project, workspace=scope.workspace,
                 groups=["engineers"], role="viewer", owner=scope.owner)
    version = SimpleNamespace(config={"grants": [grant]}, version="unit")
    with db.transaction() as conn:
        tx = IdentityTransaction(db, conn)
        validate = IdentityConfigService._validate_mapping_authority
        validate(tx, version, OWNER.subject)
        with pytest.raises(AccessDeniedError):
            validate(tx, version, PEER.subject)
        grant["role"] = "developer"
        with pytest.raises(ConfigurationError):
            validate(tx, version, OWNER.subject)


def test_failed_write_rolls_back_success_audit(world, monkeypatch):
    db, spaces, scope, changes = world

    def fail(*args, **kwargs):
        raise StorageBackendError("injected write failure")

    monkeypatch.setattr(changes.store, "upsert_membership", fail)
    with pytest.raises(StorageBackendError):
        changes.change(OWNER, scope, "user:rollback", Role.VIEWER, "rolled-back")
    assert spaces.membership("user:rollback", scope) is None
    with db.connection() as conn:
        assert db.fetch_all(conn, "SELECT outcome FROM platform_audit WHERE request_id='rolled-back'") == [
            {"outcome": "denied"}
        ]


def test_token_projection_deactivation_and_execution(world):
    db, spaces, scope, changes = world
    subject = "service:ci"
    other = spaces.create_workspace("team", "core", "second", OWNER.subject, "second",
                                    WorkspaceVisibility.SHARED)
    spaces.upsert_membership(subject, other, Role.DEVELOPER)
    store = MySQLServiceTokenStore(db)
    credential = store.issue(subject=subject, scope=scope, role=Role.DEVELOPER)
    principal = store.authenticate(credential.token)
    assert [item.scope_key for item in _spaces(principal, SimpleNamespace(spaces=spaces))] == [scope.scope_key]
    with pytest.raises(AccessDeniedError):
        changes.change(principal, other, subject, None, "service")
    gate = ExecutionAuthorizationGate(db, mode=AuthMode.LOCAL)
    doc = dict(subject=subject, scope=scope.model_dump(mode="json"), kind="service",
               token_id=credential.record.token_id)
    gate.check_orfs(doc, scope, "test", subject)
    with pytest.raises(AuthenticationError):
        gate.check_orfs(dict(doc, scope=other.model_dump(mode="json")), other, "test", subject)
    started = Event()

    def authenticate():
        started.set()
        return store.authenticate(credential.token)

    with ThreadPoolExecutor(1) as pool:
        with db.transaction() as conn:
            tx = IdentityTransaction(db, conn)
            assert store.get_with_scope(doc["token_id"], connection=conn)
            current = tx.get("tokens", doc["token_id"], lock=True)
            future = pool.submit(authenticate)
            assert started.wait(timeout=5)
            assert not future.done()
            tx.put("tokens", doc["token_id"], dict(current, enabled=False))
        with pytest.raises(AuthenticationError):
            future.result(timeout=10)
    for _ in range(3):
        with pytest.raises(AuthenticationError):
            store.authenticate(credential.token)
    with pytest.raises(AuthenticationError):
        gate.check_orfs(doc, scope, "test", subject)


def test_revoked_token_has_no_execution_or_authentication(world):
    db, _, scope, _ = world
    store = MySQLServiceTokenStore(db)
    token = store.issue(subject="service:revoked", scope=scope, role=Role.DEVELOPER)
    assert store.revoke(token.record.token_id)
    with pytest.raises(AuthenticationError):
        store.authenticate(token.token)
    doc = dict(subject=token.record.subject, scope=scope.model_dump(mode="json"),
               kind="service", token_id=token.record.token_id)
    with pytest.raises(AuthenticationError):
        ExecutionAuthorizationGate(db).check_orfs(doc, scope, "test", token.record.subject)


def test_execution_rechecks_membership_and_password(world):
    db, _, scope, changes = world
    gate = ExecutionAuthorizationGate(db, mode=AuthMode.LOCAL)
    doc = experiment_delegation(PEER.subject, scope)
    changes.change(OWNER, scope, PEER.subject, Role.DEVELOPER, "execute")
    gate.check_orfs(doc, scope, "test", PEER.subject)
    with db.transaction() as conn:
        IdentityTransaction(db, conn).put("executions", "test", doc, new=True)
    gate.check("test", scope)
    for fields in (dict(must_change_password=True), dict(enabled=False)):
        with db.transaction() as conn:
            tx = IdentityTransaction(db, conn)
            tx.put("users", PEER.subject, IdentityUser(subject=PEER.subject, **fields).stored())
        with pytest.raises(AuthenticationError):
            gate.check_orfs(doc, scope, "test", PEER.subject)
        with pytest.raises(AuthenticationError):
            gate.check("test", scope)
        with pytest.raises(AccessDeniedError):
            changes.change(PEER, scope, PEER.subject, None, "disabled")
    with db.transaction() as conn:
        IdentityTransaction(db, conn).put("users", PEER.subject, IdentityUser(subject=PEER.subject).stored())
    changes.change(OWNER, scope, PEER.subject, None, "revoke")
    with pytest.raises(AccessDeniedError):
        gate.check_orfs(doc, scope, "test", PEER.subject)


def test_unbound_legacy_requires_exact_source_and_target(world, monkeypatch):
    db, _, scope, _ = world
    legacy = LegacyRunMap(db)
    run = "v2-old"
    MySqlRunStore(db).create(RunRecord(run, "core", "PENDING", {}, datetime.now(UTC)))
    with db.transaction() as conn:
        source = db.fetch_one(conn, "SELECT * FROM platform_runs WHERE run_id=%s", (run,))
        digest = sha256_of(_encode([source, None, {}, None]))
        db.execute(conn, "INSERT INTO platform_unified_history "
                   "(source,legacy_id,classification,legacy_state,evidence_json,source_sha256) "
                   "VALUES ('v2_mysql',%s,'legacy/unbound','PENDING',%s,%s)",
                   (run, json.dumps({"binding_present": False}), digest))
    calls = []
    args = dict(scope=scope, legacy_run_id=run, mapped_by=OWNER.subject,
                manifest=lambda key: calls.append(key) or [key])
    target = scope.model_dump(mode="json")
    for approval in ({}, dict(scope=target, source_sha256="bad"),
                     dict(scope=dict(target, owner=PEER.subject), source_sha256=digest)):
        monkeypatch.setenv("CDA_LEGACY_RUN_APPROVALS", json.dumps({run: approval}))
        with pytest.raises(AccessDeniedError):
            legacy.map_run(**args)
    assert not calls
    monkeypatch.setenv("CDA_LEGACY_RUN_APPROVALS", json.dumps({run: dict(scope=target, source_sha256=digest)}))
    assert legacy.map_run(**args)
    monkeypatch.delenv("CDA_LEGACY_RUN_APPROVALS")
    assert not legacy.map_run(**args)
