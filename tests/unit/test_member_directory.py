"""Account resolution and membership directory share the existing RBAC gates."""
from contextlib import nullcontext
from unittest.mock import Mock, patch

import pytest

from app.errors import AccessDeniedError, ConflictError, ResourceNotFoundError
from app.security.auth_mode import AuthMode
from app.persistence.identity_directory import MemoryIdentityRepository
from app.security.authorization import AuthorizationService, WorkspaceVisibility
from app.security.identity import Principal, PrincipalKind, RoleBinding, tenant_admin, workspace_developer
from app.security.identity_service import IdentityService
from app.security.membership_service import MembershipService, authorize_member_directory, resolve_member_account
from app.security.scope import ResourceScope, Role
from app.security.session import MemorySessionStore, SessionService

TEAM = ResourceScope.tenant_scope("acme")
PROJECT = ResourceScope.project_scope("acme", "soc")
SPACE = ResourceScope.workspace_scope("acme", "soc", "dev", "user:owner")


@pytest.fixture
def authz() -> AuthorizationService:
    directory = Mock()
    directory.scope_exists.return_value = True
    directory.workspace_visibility.return_value = WorkspaceVisibility.SHARED
    return AuthorizationService(directory)


def test_directory_permissions(authz: AuthorizationService) -> None:
    admin = tenant_admin("acme", "user:admin")
    project_manager = Principal(subject="user:manager", kind=PrincipalKind.USER,
                                bindings=(RoleBinding(scope=TEAM, role=Role.PROJECT_ADMIN),))
    authorize_member_directory(authz, admin, TEAM, "test")
    authorize_member_directory(authz, project_manager, PROJECT, "test")
    for actor, target in [(admin, SPACE), (project_manager, TEAM),
                          (admin, ResourceScope.project_scope("other", "soc"))]:
        with pytest.raises(AccessDeniedError):
            authorize_member_directory(authz, actor, target, "test")


def test_resolve_local_username_only_after_authorization(authz: AuthorizationService) -> None:
    identities = IdentityService(MemoryIdentityRepository(), authz, SessionService(MemorySessionStore()))
    user = identities.bootstrap("Alice", "A-long-test-password-123")
    with identities.repository.transaction() as tx:
        assert tx.member_names([user.subject, "user:missing"]) == {user.subject: "Alice"}
    owner = workspace_developer("acme", "soc", "dev", "user:owner")
    assert resolve_member_account(authz, owner, SPACE, "r", "alice", identities, None) == (user.subject, "Alice")
    with pytest.raises(ResourceNotFoundError):
        resolve_member_account(authz, owner, SPACE, "r", "ali", identities, None)
    with pytest.raises(AccessDeniedError):
        resolve_member_account(authz, owner, PROJECT, "r", "alice", identities, None)
    with pytest.raises(AccessDeniedError):
        resolve_member_account(authz, tenant_admin("acme", "user:a"), SPACE, "r", "alice", identities, None)


@pytest.mark.parametrize("expected,desired", [("absent", Role.DEVELOPER), (Role.DEVELOPER, None)])
def test_stale_membership_review_cannot_replace_or_delete_a_role(expected, desired) -> None:
    db = Mock()
    db.transaction.return_value = nullcontext(Mock())
    service = MembershipService(db, AuthMode.LOCAL_TOKEN)
    service.store = Mock()
    service.store.membership.return_value = Mock(role=Role.VIEWER, source="manual")
    admin = tenant_admin("acme", "user:admin")
    with patch("app.security.membership_service._ChangeDirectory") as directory, \
            patch("app.security.membership_service.MySQLDirectory"):
        directory.return_value.bindings_for.return_value = admin.bindings
        with pytest.raises(ConflictError):
            service.change(admin, PROJECT, "user:alice", desired, "r", expected_role=expected)
    service.store.upsert_membership.assert_not_called()
    service.store.remove_membership.assert_not_called()
