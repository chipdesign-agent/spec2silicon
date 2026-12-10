"""统一授权裁决（A 批）。

所有企业接口、Artifact 读取、SSE 订阅与导出都必须经过本模块，而不是各自
比较字符串或信任请求里的 scope：

* 先确认对象存在且当前主体可见（不可见统一 404，避免探测）；
* 个人工作区默认私有：即使持有团队管理员角色，也不能读取他人个人源码、
  日志或产物；只有显式开启 ``allow_private_break_glass`` 时才放行，并写审计；
* 角色随绑定层级继承（团队 → 项目 → 工作区），动作到最低角色的映射集中在
  :data:`MIN_ROLE`，避免同一动作在不同接口上有不同门槛。
"""

from __future__ import annotations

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
        Action.CANCEL_RUN,
        Action.RETRY_JOB,
        Action.REVIEW_PATCH,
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
        if require_workspace_member and visibility is WorkspaceVisibility.PRIVATE and scope.owner != principal.subject:
            denied_reason = "not_private_workspace_owner"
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

        if scope.level is not ResourceLevel.WORKSPACE or scope.owner != principal.subject:
            raise AccessDeniedError("只有个人空间所有者可以修改该空间")

    def require_can_grant(
        self,
        principal: Principal,
        scope: ResourceScope,
        role: Role,
        *,
        request_id: str = "",
    ) -> AuthorizationDecision:
        """成员授予不得提权：只能给出不高于自身在该作用域的角色。"""

        decision = self.authorize(
            principal,
            scope,
            Action.MANAGE_MEMBERS,
            target_type="membership",
            request_id=request_id,
        )
        if ROLE_RANK[role] > ROLE_RANK[decision.role]:
            raise AccessDeniedError(
                "不能授予高于自身的角色", requested=role.value, actual=decision.role.value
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
            )
        )


__all__ = [
    "AUDITED_ACTIONS",
    "MIN_ROLE",
    "Action",
    "AuditEvent",
    "AuditOutcome",
    "AuthorizationDecision",
    "AuthorizationService",
    "Directory",
    "WorkspaceVisibility",
]
