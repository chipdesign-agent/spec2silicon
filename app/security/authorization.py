"""统一授权裁决（A 批）。

所有企业接口、Artifact 读取、SSE 订阅与导出都必须经过本模块，而不是各自
比较字符串或信任请求里的 scope：

* 先确认对象存在且当前主体可见（不可见统一 404，避免探测）；
* 个人工作区默认私有：即使持有团队管理员角色，也不能读取他人个人源码、
  日志或产物；只有显式开启 ``allow_private_break_glass`` 时才放行，并写审计；
* ``shared`` 只把个人工作区**对项目成员开放阅读**：可见性本身不是授权，不会
  把项目级角色翻译成他人工作区里的写权或执行权；
* 写/执行只认两种来源：工作区所有者本人，或绑定在该工作区上、角色达标的
  直接成员绑定；
* 工作区的成员表由所有者管理：管理员不能替所有者增删成员，也不能给自己
  通过成员接口升权（见 :meth:`AuthorizationService.require_can_grant`）；
* 角色随绑定层级继承（团队 → 项目 → 工作区），动作到最低角色的映射集中在
  :data:`MIN_ROLE`，避免同一动作在不同接口上有不同门槛。
"""

from __future__ import annotations

from collections.abc import Callable

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.errors import AccessDeniedError, ResourceNotFoundError
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ROLE_RANK, ResourceLevel, ResourceScope, Role, role_at_least


class WorkspaceVisibility(StrEnum):
    """工作区可见性：个人私有，或显式发布给项目共享。"""

    PRIVATE = "private"
    SHARED = "shared"


class Action(StrEnum):
    """需要授权的动作；新增动作必须同时补 :data:`MIN_ROLE`。"""

    COLLABORATE = "collaborate"
    READ = "read"
    VIEW_DESIGN = "view_design"
    EDIT_DESIGN = "edit_design"
    COMMIT_DESIGN_REVISION = "commit_design_revision"
    MANAGE_VERIFICATION_TASK = "manage_verification_task"
    MANAGE_SIMULATOR_PROFILES = "manage_simulator_profiles"
    VIEW_EXECUTION = "view_execution"
    RETRY_JOB = "retry_job"
    DOWNLOAD_ARTIFACT = "download_artifact"
    EXPORT = "export"
    CREATE_RUN = "create_run"
    MODIFY_RUN = "modify_run"
    CANCEL_RUN = "cancel_run"
    REFINE_RTL = "refine_rtl"
    REVIEW_PATCH = "review_patch"
    RERUN_FROM_NODE = "rerun_from_node"
    CREATE_PROJECT = "create_project"
    EDIT_PROJECT = "edit_project"
    CREATE_WORKSPACE = "create_workspace"
    PUBLISH_WORKSPACE = "publish_workspace"
    MANAGE_MEMBERS = "manage_members"
    PUBLISH_ASSET = "publish_asset"
    MANAGE_ASSETS = "manage_assets"
    MANAGE_REGISTRY = "manage_registry"
    MANAGE_QUOTAS = "manage_quotas"
    MANAGE_SETTINGS = "manage_settings"
    READ_AUDIT = "read_audit"


#: 动作的最低角色；作用域层级只影响绑定是否覆盖，不改变该门槛。
MIN_ROLE: dict[Action, Role] = {
    Action.COLLABORATE: Role.VIEWER,
    Action.READ: Role.VIEWER,
    Action.VIEW_DESIGN: Role.VIEWER,
    Action.EDIT_DESIGN: Role.DEVELOPER,
    Action.COMMIT_DESIGN_REVISION: Role.DEVELOPER,
    Action.MANAGE_VERIFICATION_TASK: Role.DEVELOPER,
    # 仿真器配方能决定一次运行声明什么能力，但启用它并不产生任何证据；
    # 真实结论仍然只来自 results.xml，因此门槛与 Verification Task 同级。
    Action.MANAGE_SIMULATOR_PROFILES: Role.DEVELOPER,
    Action.VIEW_EXECUTION: Role.VIEWER,
    Action.RETRY_JOB: Role.DEVELOPER,
    Action.DOWNLOAD_ARTIFACT: Role.VIEWER,
    Action.EXPORT: Role.VIEWER,
    Action.CREATE_RUN: Role.DEVELOPER,
    Action.MODIFY_RUN: Role.DEVELOPER,
    Action.CANCEL_RUN: Role.DEVELOPER,
    Action.REFINE_RTL: Role.DEVELOPER,
    # 补丁审批能派生新 Revision 与子 Run，门槛与提交 Revision 同级且必须留审计。
    Action.REVIEW_PATCH: Role.DEVELOPER,
    Action.RERUN_FROM_NODE: Role.DEVELOPER,
    Action.CREATE_PROJECT: Role.TENANT_ADMIN,
    Action.EDIT_PROJECT: Role.PROJECT_ADMIN,
    Action.CREATE_WORKSPACE: Role.DEVELOPER,
    Action.PUBLISH_WORKSPACE: Role.DEVELOPER,
    Action.MANAGE_MEMBERS: Role.PROJECT_ADMIN,
    Action.PUBLISH_ASSET: Role.PROJECT_ADMIN,
    Action.MANAGE_ASSETS: Role.PROJECT_ADMIN,
    Action.MANAGE_REGISTRY: Role.PROJECT_ADMIN,
    Action.MANAGE_QUOTAS: Role.TENANT_ADMIN,
    Action.MANAGE_SETTINGS: Role.TENANT_ADMIN,
    Action.READ_AUDIT: Role.TENANT_ADMIN,
}

#: 这些动作即使只读也要留审计（凭据之外的最小可追溯集合）。
AUDITED_ACTIONS: frozenset[Action] = frozenset(
    {
        Action.DOWNLOAD_ARTIFACT,
        Action.EDIT_DESIGN,
        Action.COMMIT_DESIGN_REVISION,
        Action.MANAGE_VERIFICATION_TASK,
        Action.MANAGE_SIMULATOR_PROFILES,
        Action.CREATE_RUN,
        Action.MODIFY_RUN,
        Action.CANCEL_RUN,
        Action.RETRY_JOB,
        Action.REFINE_RTL,
        Action.REVIEW_PATCH,
        Action.RERUN_FROM_NODE,
        Action.EXPORT,
        Action.READ_AUDIT,
        Action.CREATE_PROJECT,
        Action.EDIT_PROJECT,
        Action.CREATE_WORKSPACE,
        Action.PUBLISH_WORKSPACE,
        Action.MANAGE_MEMBERS,
        Action.MANAGE_ASSETS,
        Action.MANAGE_REGISTRY,
        Action.MANAGE_QUOTAS,
        Action.MANAGE_SETTINGS,
        Action.PUBLISH_ASSET,
    }
)


#: 会改写工作区内容或产生执行证据的动作。这些动作**一律**要求工作区级直接
#: 授权（见 :meth:`AuthorizationService._can_modify_workspace`），不依赖调用方
#: 记得传 ``require_workspace_member``：漏传一个入口就等于没有门禁。
WORKSPACE_WRITE_ACTIONS: frozenset[Action] = frozenset(
    {
        Action.EDIT_DESIGN,
        Action.COMMIT_DESIGN_REVISION,
        Action.MANAGE_VERIFICATION_TASK,
        Action.MANAGE_SIMULATOR_PROFILES,
        Action.CREATE_RUN,
        Action.MODIFY_RUN,
        Action.CANCEL_RUN,
        Action.RETRY_JOB,
        Action.REFINE_RTL,
        Action.REVIEW_PATCH,
        Action.RERUN_FROM_NODE,
        Action.PUBLISH_WORKSPACE,
        # 这两项门槛是 PROJECT_ADMIN，但资源挂在个人工作区里（legacy 资产迁移、
        # EDA Provider 注册），同样不能由 shared 可见性代授。
        Action.MANAGE_ASSETS,
        Action.MANAGE_REGISTRY,
    }
)


#: 工作区层的只读动作：由 :meth:`AuthorizationService._visibility` 回答“能不能看”，
#: 不进入写门禁。与 :data:`WORKSPACE_WRITE_ACTIONS` 互斥。
WORKSPACE_READ_ACTIONS: frozenset[Action] = frozenset(
    {
        Action.READ,
        Action.VIEW_DESIGN,
        Action.VIEW_EXECUTION,
        Action.DOWNLOAD_ARTIFACT,
        Action.EXPORT,
    }
)


#: 不作用于单个个人工作区的动作：平台/项目治理（包含成员授予本身，
#: 由 :meth:`AuthorizationService.require_can_grant` 另外把关），以及尚未接线的预留动作。
#: 新增 Action 时必须归入三个集合之一，否则
#: ``tests/unit/test_workspace_action_gating.py`` 会失败。
NON_WORKSPACE_ACTIONS: frozenset[Action] = frozenset(
    {
        Action.CREATE_PROJECT,
        Action.EDIT_PROJECT,
        Action.CREATE_WORKSPACE,
        Action.MANAGE_MEMBERS,
        Action.MANAGE_QUOTAS,
        Action.MANAGE_SETTINGS,
        Action.READ_AUDIT,
        # 已声明但全仓无使用点；接线时必须重新归类。
        Action.PUBLISH_ASSET,
    }
)


class AuditOutcome(StrEnum):
    ALLOWED = "allowed"
    DENIED = "denied"


class AuditEvent(BaseModel):
    """一条追加式审计记录；不承载凭据、日志全文或隐藏诊断。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: str
    action: Action
    scope: ResourceScope
    outcome: AuditOutcome
    target_type: str = ""
    target_id: str = ""
    request_id: str = ""
    reason: str = ""
    context: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Directory(Protocol):
    """授权所需的最小目录查询；生产实现走 MySQL，测试可注入内存实现。"""

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        """返回该主体当前生效的全部角色绑定。"""

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        """工作区可见性；对象不存在时返回 ``None``（调用方映射为 404）。"""

    def scope_exists(self, scope: ResourceScope) -> bool:
        """团队/项目/工作区是否存在；不存在与不可见对外表现一致。"""

    def record_audit(self, event: AuditEvent) -> None:
        """追加审计；实现必须只允许插入，不允许更新或删除。"""


class AuthorizationDecision(BaseModel):
    """允许访问后返回的裁决，供调用方记录实际使用的角色与作用域。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: str
    action: Action
    scope: ResourceScope
    role: Role

    def describe(self) -> dict[str, object]:
        return {
            "subject": self.subject,
            "action": self.action.value,
            "scope": self.scope.describe(),
            "role": self.role.value,
        }


class AuthorizationService:
    """把「主体 + 作用域 + 动作」裁决为允许或明确拒绝。"""

    def __init__(
        self,
        directory: Directory,
        *,
        allow_private_break_glass: bool = False,
    ) -> None:
        self._directory = directory
        #: 默认关闭：个人空间内容不因管理角色自动公开；开启时必须逐次留审计。
        self._allow_private_break_glass = allow_private_break_glass

    # ------------------------------------------------------------------ 装配

    def principal(
        self,
        subject: str,
        *,
        kind: PrincipalKind,
        issuer: str = "",
        display_name: str | None = None,
    ) -> Principal:
        """按目录中的当前成员关系构造主体（每次请求重新加载，权限立即生效）。"""

        return Principal(
            subject=subject,
            kind=kind,
            issuer=issuer,
            display_name=display_name,
            bindings=self._directory.bindings_for(subject),
        )

    # ------------------------------------------------------------------ 裁决

    def authorize(
        self,
        principal: Principal,
        scope: ResourceScope,
        action: Action,
        *,
        target_type: str = "",
        target_id: str = "",
        request_id: str = "",
        require_workspace_member: bool = False,
        owner_subject: str | None = None,
    ) -> AuthorizationDecision:
        """不可见 → 404；可见但角色不足 → 403；两者都写审计。"""

        visibility = self._visibility(principal, scope)
        if visibility is None:
            self._audit(
                principal,
                scope,
                action,
                AuditOutcome.DENIED,
                target_type,
                target_id,
                request_id,
                reason="scope_unavailable",
            )
            raise ResourceNotFoundError("作用域不存在或不可见", level=scope.level.value)

        role = principal.role_in(scope)
        required = MIN_ROLE[action]
        if action in {Action.EXPORT, Action.DOWNLOAD_ARTIFACT} and scope.workspace:
            restricted = getattr(self._directory, "restricted_exports", None)
            if restricted and restricted(scope):
                required = Role.DEVELOPER
                require_workspace_member = True
        if action is Action.MANAGE_MEMBERS and scope.level is ResourceLevel.TENANT:
            required = Role.TENANT_ADMIN
        if not role_at_least(role, required):
            self._audit(
                principal,
                scope,
                action,
                AuditOutcome.DENIED,
                target_type,
                target_id,
                request_id,
                reason="insufficient_role",
            )
            raise AccessDeniedError(
                "当前角色不足以执行该动作",
                action=action.value,
                required=required.value,
                actual=None if role is None else role.value,
            )

        denied_reason = ""
        if (require_workspace_member or action in WORKSPACE_WRITE_ACTIONS) and not self._can_modify_workspace(
            principal, scope, required, visibility,
        ):
            # 写/执行不得由可见性代授：shared 只是开放阅读，项目级继承不适用于此处。
            denied_reason = "not_workspace_member"
        elif owner_subject is not None and principal.subject != owner_subject and not role_at_least(
            role, Role.PROJECT_ADMIN,
        ):
            denied_reason = "not_target_owner_or_admin"
        if denied_reason:
            self._audit(principal, scope, action, AuditOutcome.DENIED, target_type, target_id,
                        request_id, reason=denied_reason)
            raise AccessDeniedError("只有所有者或具备相应权限的管理员可以执行该动作", action=action.value)

        decision = AuthorizationDecision(
            subject=principal.subject, action=action, scope=scope, role=role  # type: ignore[arg-type]
        )
        break_glass = visibility is WorkspaceVisibility.PRIVATE and scope.owner != principal.subject
        if action in AUDITED_ACTIONS or break_glass:
            self._audit(
                principal,
                scope,
                action,
                AuditOutcome.ALLOWED,
                target_type,
                target_id,
                request_id,
                reason="private_break_glass" if break_glass else "",
            )
        return decision

    def require_executable_workspace(
        self,
        principal: Principal,
        scope: ResourceScope,
        action: Action,
        *,
        target_type: str = "workspace",
        target_id: str = "",
        request_id: str = "",
        owner_subject: str | None = None,
    ) -> AuthorizationDecision:
        """执行写入必须属于工作区；私有空间的只读特批不授予写权限。"""
        if not scope.executable:
            raise ResourceNotFoundError("可执行 run 必须位于工作区作用域", level=scope.level.value)
        return self.authorize(
            principal, scope, action, target_type=target_type,
            target_id=target_id or scope.workspace or "", request_id=request_id,
            require_workspace_member=True, owner_subject=owner_subject,
        )

    def require_owner(self, principal: Principal, scope: ResourceScope) -> None:
        """个人空间的成员/凭据管理只允许所有者本人。"""

        if (principal.kind is not PrincipalKind.USER or scope.level is not ResourceLevel.WORKSPACE
                or scope.owner != principal.subject):
            raise AccessDeniedError("只有个人空间所有者可以修改该空间")

    def require_can_grant(
        self,
        principal: Principal,
        scope: ResourceScope,
        role: Role | None,
        *,
        subject: str = "",
        previous: Role | None = None,
        load_previous: Callable[[], Role | None] | None = None,
        request_id: str = "",
    ) -> AuthorizationDecision:
        """成员变更的多重限制：不收提权、不代作主、不自升迁。

        工作区的成员表属于所有者：项目/租户管理员能看到共享空间，不代表可以
        往里塞人，也不代表可以把所有者踢出去。否则“写需要直接绑定”这道门可以用
        “先给自己授权”反向绕过，私有隔离也能被管理员代授。

        判定顺序很关键：先走 :meth:`authorize` 保证“不可用仍统一 404”，再叠加
        所有者与自升迁规则，不给外部探测工作区是否存在留通道。
        """

        decision = self._authorize_membership(principal, scope, subject, request_id)
        # Only an authorized manager may observe the target's existence or source.
        if subject == scope.owner and role is not Role.DEVELOPER:
            raise AccessDeniedError("工作区所有者必须保留直接开发权限")
        if subject == principal.subject and role is not None and scope.owner != principal.subject:
            # 自助降级（退出空间）允许；自助提升一律拒绝，不论目标层级。
            # 所有者例外：他已拥有写权，给自己补绑定不构成提权，否则会把空间锁死。
            current = principal.role_bound_at(scope)
            if current is None or ROLE_RANK[role] >= ROLE_RANK[current]:
                self._audit(
                    principal, scope, Action.MANAGE_MEMBERS, AuditOutcome.DENIED, "membership", subject,
                    request_id, reason="self_privilege_escalation",
                )
                raise AccessDeniedError(
                    "不能通过成员接口提升自己的权限",
                    action=Action.MANAGE_MEMBERS.value,
                    requested=role.value,
                )
        if load_previous is not None:
            previous = load_previous()
        for ceiling in (previous, role):
            if ceiling is not None and ROLE_RANK[ceiling] > ROLE_RANK[decision.role]:
                raise AccessDeniedError(
                    "不能变更高于自身的角色", requested=ceiling.value, actual=decision.role.value
                )
        # 变更明细单独落一条带上下文的审计：谁把谁从什么角色改到什么角色、资归谁。
        self._audit(
            principal,
            scope,
            Action.MANAGE_MEMBERS,
            AuditOutcome.ALLOWED,
            "membership",
            subject,
            request_id,
            reason="",
            context={
                "operation": "revoke" if role is None else "grant",
                "grantee": subject,
                "from_role": None if previous is None else previous.value,
                "to_role": None if role is None else role.value,
                "resource_owner": scope.owner,
                "scope_level": scope.level.value,
            },
        )
        return decision

    # ------------------------------------------------------------------ 查询

    def visible_scope_keys(self, principal: Principal) -> tuple[str, ...]:
        """当前主体可见的 scope_key（用于列表查询的数据库过滤）。"""

        keys: list[str] = []
        for binding in principal.bindings:
            key = binding.scope.scope_key
            if key not in keys:
                keys.append(key)
        return tuple(keys)

    # ------------------------------------------------------------------ 内部

    def _authorize_membership(
        self, principal: Principal, scope: ResourceScope, subject: str, request_id: str
    ) -> AuthorizationDecision:
        """成员变更的入口授权：工作区看所有权，项目/团队看管理角色。

        工作区是个人资源边界，成员表由所有者做主；拿 PROJECT_ADMIN 当门槛会得到
        相反的结果：管理员能代人增删成员，所有者反而进不去。
        """

        if principal.kind is not PrincipalKind.USER:
            raise AccessDeniedError("只有用户可以管理成员")
        if scope.level is not ResourceLevel.WORKSPACE:
            return self.authorize(
                principal, scope, Action.MANAGE_MEMBERS, target_type="membership",
                target_id=subject, request_id=request_id,
            )
        # 先探可见性：私有空间对非所有者仍然统一 404，不留探测面。
        if self._visibility(principal, scope) is None:
            self._audit(
                principal, scope, Action.MANAGE_MEMBERS, AuditOutcome.DENIED, "membership", subject,
                request_id, reason="scope_unavailable",
            )
            raise ResourceNotFoundError("作用域不存在或不可见", level=scope.level.value)
        if scope.owner != principal.subject and subject != principal.subject:
            # 非所有者只能自己退出，不能替别人改成员表。
            self._audit(
                principal, scope, Action.MANAGE_MEMBERS, AuditOutcome.DENIED, "membership", subject,
                request_id, reason="not_workspace_owner",
            )
            raise AccessDeniedError("只有工作区所有者可以管理该空间的成员", action=Action.MANAGE_MEMBERS.value)
        role = principal.role_in(scope)
        if principal.subject == scope.owner:
            # Owners can repair a missing / downgraded direct binding.
            if not role_at_least(role, Role.DEVELOPER):
                role = Role.DEVELOPER
        elif role is None:
            raise AccessDeniedError("只能退出本人已加入的工作区")
        return AuthorizationDecision(
            subject=principal.subject, action=Action.MANAGE_MEMBERS, scope=scope, role=role
        )

    def _can_modify_workspace(
        self,
        principal: Principal,
        scope: ResourceScope,
        required: Role,
        visibility: WorkspaceVisibility | None,
    ) -> bool:
        """工作区写/执行的唯一门禁：所有者，或该工作区上角色达标的直接绑定。

        故意不看 :meth:`Principal.role_in`：项目/团队绑定只能回答"能不能读"，
        一旦让它们回答"能不能写"，shared 就会退化成隐式授权。
        私有工作区对非所有者一律不授予写，即使开启了只读特批。
        """
        if scope.level is not ResourceLevel.WORKSPACE:
            return True
        if scope.owner == principal.subject:
            return True
        if visibility is not WorkspaceVisibility.SHARED:
            return False
        # 工作区级绑定的角色上限就是 developer（见 ``scope.ALLOWED_ROLES``）：
        # 高于 developer 的门槛原样比到这一层会永远为假，把“需要直接成员”误变成
        # “只许所有者”。这里只降到该层可达的上限，真实角色门槛仍由上面的
        # ``Principal.role_in`` 继承检查把关。
        required = min(required, Role.DEVELOPER, key=lambda item: ROLE_RANK[item])
        return role_at_least(principal.role_bound_at(scope), required)

    def _visibility(
        self, principal: Principal, scope: ResourceScope
    ) -> WorkspaceVisibility | None:
        if scope.level is ResourceLevel.WORKSPACE:
            visibility = self._directory.workspace_visibility(scope)
            if visibility is None:
                return None
            if visibility is WorkspaceVisibility.SHARED:
                return visibility
            if scope.owner == principal.subject:
                return visibility
            if self._allow_private_break_glass and principal.has_role(
                ResourceScope.tenant_scope(scope.tenant), Role.TENANT_ADMIN
            ):
                return visibility
            return None
        if not self._directory.scope_exists(scope):
            return None
        return WorkspaceVisibility.SHARED

    def _audit(
        self,
        principal: Principal,
        scope: ResourceScope,
        action: Action,
        outcome: AuditOutcome,
        target_type: str,
        target_id: str,
        request_id: str,
        *,
        reason: str,
        context: dict[str, Any] | None = None,
    ) -> None:
        self._directory.record_audit(
            AuditEvent(
                subject=principal.subject,
                action=action,
                scope=scope,
                outcome=outcome,
                target_type=target_type,
                target_id=target_id,
                request_id=request_id,
                reason=reason,
                context=context or {},
            )
        )


__all__ = [
    "AUDITED_ACTIONS",
    "MIN_ROLE",
    "NON_WORKSPACE_ACTIONS",
    "WORKSPACE_READ_ACTIONS",
    "WORKSPACE_WRITE_ACTIONS",
    "Action",
    "AuditEvent",
    "AuditOutcome",
    "AuthorizationDecision",
    "AuthorizationService",
    "Directory",
    "WorkspaceVisibility",
]
