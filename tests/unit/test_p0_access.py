"""Regression tests for credential boundaries and ORFS authorization checkpoints."""
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.api.v3.app import _require_workspace_admin
from app.api.v3.schemas import WorkspaceCreateRequest
from app.errors import AccessDeniedError, AuthenticationError, ConfigurationError
from app.security.authorization import Action
from app.security.execution_authorization import experiment_delegation
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.oidc import GroupRoleMapping, RoleGrant
from app.security.scope import ResourceScope, Role
from tests.unit.test_orfs_manager import RUN_ID, manager, scope, submit
from tests.unit.test_workspace_action_gating import ADMIN, OWNER, PROJECT, TENANT, service, workspace_scope


def test_service_cannot_govern_a_workspace_even_when_owner_name_matches():
    authz, _ = service()
    actor = Principal(subject="service:old", kind=PrincipalKind.SERVICE)
    target = ResourceScope.workspace_scope("t", "p", "w", actor.subject)
    with pytest.raises(AccessDeniedError):
        authz.require_owner(actor, target)
    with pytest.raises(AccessDeniedError):
        authz.require_can_grant(actor, target, Role.DEVELOPER, subject=OWNER)
    with pytest.raises(AccessDeniedError):
        _require_workspace_admin(actor, target)
    with pytest.raises(ValidationError):
        WorkspaceCreateRequest(tenant="t", project="p", workspace="w", owner=actor.subject)


def test_tenant_management_and_original_role_ceiling():
    tenant = ResourceScope.tenant_scope(TENANT)
    project = ResourceScope.project_scope(TENANT, PROJECT)
    authz, _ = service(extra_bindings={ADMIN: (RoleBinding(scope=tenant, role=Role.PROJECT_ADMIN),)})
    actor = authz.principal(ADMIN, kind=PrincipalKind.USER)
    with pytest.raises(AccessDeniedError):
        authz.authorize(actor, tenant, Action.MANAGE_MEMBERS)
    with pytest.raises(AccessDeniedError):
        authz.require_can_grant(actor, project, Role.VIEWER, subject=OWNER, previous=Role.TENANT_ADMIN)
    authz.require_can_grant(actor, project, Role.VIEWER, subject=OWNER, previous=Role.DEVELOPER)


@pytest.mark.parametrize("role", [None, Role.VIEWER])
def test_owner_binding_is_recoverable_but_not_removable(role):
    authz, _ = service()
    actor = Principal(subject=OWNER, kind=PrincipalKind.USER)
    authz.require_can_grant(actor, workspace_scope(), Role.DEVELOPER, subject=OWNER)
    with pytest.raises(AccessDeniedError):
        authz.require_can_grant(actor, workspace_scope(), role, subject=OWNER)


def test_ambiguous_idp_results_never_depend_on_rule_order():
    a = RoleGrant(tenant=TENANT, role=Role.VIEWER, groups=("a",))
    b = RoleGrant(tenant=TENANT, role=Role.DEVELOPER, groups=("b",))
    for rules in ((a, b), (b, a)):
        with pytest.raises(ConfigurationError):
            GroupRoleMapping(rules).bindings_for(("a", "b"))
    assert GroupRoleMapping((a, a)).bindings_for(("a",)) == (a.to_binding(),)


@pytest.mark.parametrize("deny_at", [2, 3])
def test_orfs_revocation_before_execution_or_publication(deny_at):
    mgr, db, _, runners = manager()
    gate = Mock()
    gate.check_orfs.side_effect = [None] * (deny_at - 1) + [AuthenticationError("revoked")]
    mgr._execution_gate = gate
    document = experiment_delegation("user:alice", scope())
    submit(mgr, authorization=document)
    mgr.drain()
    assert gate.check_orfs.call_count == deny_at
    gate.check_orfs.assert_called_with(document, scope(), RUN_ID, "user:alice")
    assert len(runners) == deny_at - 2
    assert db.rows[RUN_ID]["status"] == "failed"
    assert not db.rows[RUN_ID]["report_json"]
