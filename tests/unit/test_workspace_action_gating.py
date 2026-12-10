"""Action 分类与工作区门禁完整性（无数据库，纯授权层）。

这里守的是两条容易在演进中悄悄失效的不变量：

1. 每个 :class:`Action` 必须被显式归类为「工作区读」「工作区写/执行」或
   「不作用于个人工作区」。新增动作时若漏归类，本文件失败——因为写门禁是按
   集合触发的，漏一个就等于该入口没有门禁。
2. 归类为写/执行的动作，必须真的被 :meth:`AuthorizationService.authorize` 拒掉，
   且拒绝理由是工作区成员门禁，而不是角色不足。否则分类只是注释。
"""

from __future__ import annotations

import pytest

from app.errors import AccessDeniedError, ResourceNotFoundError
from app.security.authorization import (
    AUDITED_ACTIONS,
    MIN_ROLE,
    NON_WORKSPACE_ACTIONS,
    WORKSPACE_READ_ACTIONS,
    WORKSPACE_WRITE_ACTIONS,
    Action,
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role

OWNER = "user:space-owner"
ADMIN = "user:project-admin"

TENANT, PROJECT, WORKSPACE = "gate-tenant", "gate-project", "ws-gate"


class _Directory:
    """内存目录：绑定可查，可见性可调，审计留在列表里供断言。"""

    def __init__(self, bindings: dict[str, tuple[RoleBinding, ...]]) -> None:
        self._bindings = bindings
        self.visibility = WorkspaceVisibility.SHARED
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return self._bindings.get(subject, ())

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return self.visibility

    def scope_exists(self, scope: ResourceScope) -> bool:
        return True

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)


def workspace_scope() -> ResourceScope:
    return ResourceScope.workspace_scope(TENANT, PROJECT, WORKSPACE, OWNER)


def service(
    *, break_glass: bool = False, visibility: WorkspaceVisibility = WorkspaceVisibility.SHARED,
    extra_bindings: dict[str, tuple[RoleBinding, ...]] | None = None,
) -> tuple[AuthorizationService, _Directory]:
    scope = workspace_scope()
    bindings: dict[str, tuple[RoleBinding, ...]] = {
        # 只有项目级绑定：能读共享工作区，不代表能在里面写。
        ADMIN: (RoleBinding(scope=ResourceScope.project_scope(TENANT, PROJECT), role=Role.PROJECT_ADMIN),),
        OWNER: (RoleBinding(scope=scope, role=Role.DEVELOPER),),
    }
    for subject, items in (extra_bindings or {}).items():
        bindings[subject] = (*bindings.get(subject, ()), *items)
    directory = _Directory(bindings)
    directory.visibility = visibility
    return AuthorizationService(directory, allow_private_break_glass=break_glass), directory


def as_admin(authz: AuthorizationService):
    return authz.principal(ADMIN, kind=PrincipalKind.USER, issuer="local")


# ---------------------------------------------------------------------- 分类


def test_every_action_is_explicitly_classified() -> None:
    """新增 Action 必须归入三个集合之一，否则写门禁会静默漏掉它。"""

    classified = WORKSPACE_WRITE_ACTIONS | WORKSPACE_READ_ACTIONS | NON_WORKSPACE_ACTIONS
    missing = sorted(action.value for action in Action if action not in classified)
    stale = sorted(action.value for action in classified if action not in set(Action))
    assert not missing, f"未归类的工作区动作：{missing}"
    assert not stale, f"归类表里存在已不存在的动作：{stale}"


def test_classification_is_mutually_exclusive() -> None:
    """同一个动作不能既是读又是写：那会让"可读不代表可写"无从判定。"""

    assert not (WORKSPACE_WRITE_ACTIONS & WORKSPACE_READ_ACTIONS)
    assert not ((WORKSPACE_WRITE_ACTIONS | WORKSPACE_READ_ACTIONS) & NON_WORKSPACE_ACTIONS)


def test_min_role_and_audit_cover_every_classified_action() -> None:
    """每个动作都有角色门槛；写/执行动作全部留审计。"""

    for action in Action:
        assert action in MIN_ROLE, f"{action.value} 缺少 MIN_ROLE 条目"
    untracked = sorted(action.value for action in WORKSPACE_WRITE_ACTIONS if action not in AUDITED_ACTIONS)
    assert not untracked, f"写/执行动作缺少审计：{untracked}"


# ---------------------------------------------------------------------- 行为


@pytest.mark.parametrize("action", sorted(WORKSPACE_WRITE_ACTIONS, key=lambda item: item.value))
def test_write_actions_all_require_workspace_membership(action: Action) -> None:
    """仅靠 shared 可见性与项目级继承，任何写/执行动作都必须被成员门禁拦下。"""

    authz, directory = service()
    with pytest.raises(AccessDeniedError):
        authz.authorize(as_admin(authz), workspace_scope(), action, request_id="gate-1")
    denied = [event for event in directory.events if event.outcome.value == "denied"]
    assert [event.reason for event in denied] == ["not_workspace_member"], denied


@pytest.mark.parametrize("action", sorted(WORKSPACE_READ_ACTIONS, key=lambda item: item.value))
def test_read_actions_are_not_gated_by_membership(action: Action) -> None:
    """读不得被成员门禁误挡：否则 shared 就白设了。"""

    authz, _ = service()
    decision = authz.authorize(as_admin(authz), workspace_scope(), action, request_id="gate-2")
    assert decision.subject == ADMIN and decision.action is action


@pytest.mark.parametrize("action", sorted(WORKSPACE_WRITE_ACTIONS, key=lambda item: item.value))
def test_executable_workspace_helper_gates_every_write_action(action: Action) -> None:
    """执行入口走 require_executable_workspace 时同样被拦：不能只修 authorize。"""

    authz, _ = service()
    with pytest.raises(AccessDeniedError):
        authz.require_executable_workspace(as_admin(authz), workspace_scope(), action, request_id="gate-5")


def test_direct_workspace_binding_unlocks_write() -> None:
    """门禁要的是绑定本身：给了工作区级 developer 就能写。"""

    scope = workspace_scope()
    authz, _ = service(extra_bindings={ADMIN: (RoleBinding(scope=scope, role=Role.DEVELOPER),)})
    decision = authz.authorize(as_admin(authz), scope, Action.EDIT_DESIGN, request_id="gate-3")
    assert decision.action is Action.EDIT_DESIGN


def test_owner_writes_without_shared_visibility() -> None:
    """所有者短路径：即使工作区仍是私有也能写。"""

    authz, _ = service(visibility=WorkspaceVisibility.PRIVATE)
    principal = authz.principal(OWNER, kind=PrincipalKind.USER, issuer="local")
    decision = authz.authorize(principal, workspace_scope(), Action.CREATE_RUN, request_id="gate-4")
    assert decision.subject == OWNER


def test_private_workspace_stays_invisible_to_project_admin() -> None:
    """未开特批时，管理员对私有工作区连读都拿不到（404，不是 403）。"""

    authz, _ = service(visibility=WorkspaceVisibility.PRIVATE)
    with pytest.raises(ResourceNotFoundError):
        authz.authorize(as_admin(authz), workspace_scope(), Action.READ, request_id="gate-6")


def test_break_glass_read_does_not_unlock_write() -> None:
    """私有特批只给读：写仍需要所有者或该工作区的直接绑定。"""

    authz, _ = service(break_glass=True, visibility=WorkspaceVisibility.PRIVATE,
                       extra_bindings={ADMIN: (RoleBinding(
                           scope=ResourceScope.tenant_scope(TENANT), role=Role.TENANT_ADMIN),)})
    assert authz.authorize(as_admin(authz), workspace_scope(), Action.READ, request_id="gate-7").action is Action.READ
    for action in sorted(WORKSPACE_WRITE_ACTIONS, key=lambda item: item.value):
        with pytest.raises(AccessDeniedError):
            authz.authorize(as_admin(authz), workspace_scope(), action, request_id="gate-8")


# ------------------------------------------------------------ 成员变更门禁


def test_admin_cannot_grant_workspace_membership_for_others() -> None:
    """非所有者不能替别人改工作区成员表，也不能踢人。"""

    authz, directory = service()
    with pytest.raises(AccessDeniedError):
        authz.require_can_grant(as_admin(authz), workspace_scope(), Role.DEVELOPER,
                                subject="user:colleague", request_id="mg-1")
    with pytest.raises(AccessDeniedError):
        authz.require_can_grant(as_admin(authz), workspace_scope(), None,
                                subject=OWNER, request_id="mg-2")
    reasons = [event.reason for event in directory.events if event.outcome.value == "denied"]
    assert reasons == ["not_workspace_owner", "not_workspace_owner"], directory.events


def test_admin_cannot_self_grant_into_foreign_workspace() -> None:
    """“先给自己授权再写”这条反向通道必须封死。"""

    authz, directory = service()
    with pytest.raises(AccessDeniedError):
        authz.require_can_grant(as_admin(authz), workspace_scope(), Role.DEVELOPER,
                                subject=ADMIN, request_id="mg-self")
    reasons = [event.reason for event in directory.events if event.outcome.value == "denied"]
    assert reasons == ["self_privilege_escalation"], directory.events


def test_membership_grant_on_private_workspace_is_404() -> None:
    """成员接口不能成为绕过私有隔离的探测面。"""

    authz, _ = service(visibility=WorkspaceVisibility.PRIVATE)
    with pytest.raises(ResourceNotFoundError):
        authz.require_can_grant(as_admin(authz), workspace_scope(), Role.DEVELOPER,
                                subject="user:colleague", request_id="mg-404")


def test_self_grant_is_refused_at_every_level() -> None:
    """自助提升一律拒绝：不论目标是工作区、项目还是团队。"""

    authz, directory = service(extra_bindings={ADMIN: (RoleBinding(
        scope=ResourceScope.tenant_scope(TENANT), role=Role.TENANT_ADMIN),)})
    scopes = {
        "workspace": workspace_scope(),
        "project": ResourceScope.project_scope(TENANT, PROJECT),
        "tenant": ResourceScope.tenant_scope(TENANT),
    }
    for level, scope in scopes.items():
        target = Role.DEVELOPER if level == "workspace" else Role.TENANT_ADMIN
        with pytest.raises(AccessDeniedError):
            authz.require_can_grant(as_admin(authz), scope, target, subject=ADMIN, request_id=f"mg-{level}")
    denied = [event for event in directory.events if event.outcome.value == "denied"]
    assert [event.reason for event in denied] == ["self_privilege_escalation"] * 3, denied


def test_self_removal_is_allowed() -> None:
    """成员自己退出别人的工作区是降级，不是提权：不能被所有者规则一刀切挡住。"""

    scope = workspace_scope()
    authz, _ = service(extra_bindings={ADMIN: (RoleBinding(scope=scope, role=Role.DEVELOPER),)})
    decision = authz.require_can_grant(as_admin(authz), scope, None, subject=ADMIN,
                                       previous=Role.DEVELOPER, request_id="mg-demote")
    assert decision.action is Action.MANAGE_MEMBERS


def test_owner_grant_records_operator_target_and_roles() -> None:
    """审计要能回答：谁、把谁、从什么角色、改到什么角色、资源归谁。"""

    scope = workspace_scope()
    authz, directory = service()
    grantee = "user:newcomer"
    authz.require_can_grant(authz.principal(OWNER, kind=PrincipalKind.USER, issuer="local"),
                            scope, Role.DEVELOPER, subject=grantee, previous=Role.VIEWER,
                            request_id="mg-grant")
    detailed = [event for event in directory.events
                if event.outcome.value == "allowed" and event.context.get("grantee") == grantee]
    assert len(detailed) == 1, directory.events
    event = detailed[0]
    assert event.subject == OWNER
    assert event.target_id == grantee
    assert event.context["from_role"] == "viewer"
    assert event.context["to_role"] == "developer"
    assert event.context["operation"] == "grant"
    assert event.context["resource_owner"] == OWNER
    assert event.scope.owner == OWNER
