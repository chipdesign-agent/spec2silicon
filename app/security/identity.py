"""身份与角色绑定模型（A 批）。

* :class:`Principal` 是已通过 OIDC / 服务令牌验证的主体；未验证的请求不会
  构造出 Principal；
* 角色绑定随作用域收窄：团队级绑定覆盖其下项目与工作区，项目级绑定覆盖其下
  工作区，工作区级绑定只覆盖该工作区；
* 个人工作区的私有性不在这里判断（需要数据库中的可见性），由
  :mod:`app.security.authorization` 统一裁决，避免同一规则两处实现。
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.security.scope import (
    ALLOWED_ROLES,
    SUBJECT_PATTERN,
    ResourceScope,
    Role,
    role_at_least,
)


class PrincipalKind(StrEnum):
    """主体类型：交互式用户或绑定了服务令牌的自动化主体。"""

    USER = "user"
    SERVICE = "service"


class RoleBinding(BaseModel):
    """一条成员关系：在某个作用域上授予某个角色。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scope: ResourceScope
    role: Role

    @model_validator(mode="after")
    def _check_role_level(self) -> RoleBinding:
        allowed = ALLOWED_ROLES[self.scope.level]
        if self.role not in allowed:
            raise ValueError(
                f"角色 {self.role.value} 不能绑定在 {self.scope.level.value} 级作用域"
            )
        return self


class Principal(BaseModel):
    """已认证主体；``bindings`` 由目录服务按当前成员关系装配。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: str
    kind: PrincipalKind
    issuer: str = ""
    display_name: str | None = None
    bindings: tuple[RoleBinding, ...] = ()

    @field_validator("subject")
    @classmethod
    def _check_subject(cls, value: str) -> str:
        candidate = (value or "").strip()
        if not SUBJECT_PATTERN.match(candidate):
            raise ValueError("subject 必须是 user:/service: 形式的主体标识")
        return candidate

    @model_validator(mode="after")
    def _check_kind_prefix(self) -> Principal:
        prefix, _, _ = self.subject.partition(":")
        if prefix != self.kind.value:
            raise ValueError("subject 前缀必须与 kind 一致")
        return self

    # ------------------------------------------------------------------ 角色

    def role_in(self, scope: ResourceScope) -> Role | None:
        """取覆盖 ``scope`` 的最高角色；没有任何绑定返回 ``None``。"""

        best: Role | None = None
        for binding in self.bindings:
            if not binding.scope.covers(scope):
                continue
            if best is None or role_at_least(binding.role, best):
                best = binding.role
        return best

    def role_bound_at(self, scope: ResourceScope) -> Role | None:
        """只取**精确**绑定在该作用域上的最高角色，不接受祖先继承。

        工作区的写/执行权只能来自这里：项目级绑定表达的是团队协作边界，
        不能翻译成对他人个人工作区的写权。
        """

        best: Role | None = None
        for binding in self.bindings:
            if binding.scope != scope:
                continue
            if best is None or role_at_least(binding.role, best):
                best = binding.role
        return best

    def has_role(self, scope: ResourceScope, required: Role) -> bool:
        return role_at_least(self.role_in(scope), required)

    def visible_tenants(self) -> tuple[str, ...]:
        seen: list[str] = []
        for binding in self.bindings:
            tenant = binding.scope.tenant
            if tenant not in seen:
                seen.append(tenant)
        return tuple(seen)

    def describe(self) -> dict[str, object]:
        """可写进会话响应/审计的主体摘要（不含邮箱等 IdP 私密声明）。"""

        return {
            "subject": self.subject,
            "kind": self.kind.value,
            "display_name": self.display_name,
            "issuer": self.issuer or None,
        }


def bindings_for(
    *scopes_and_roles: tuple[ResourceScope, Role],
) -> tuple[RoleBinding, ...]:
    """构造绑定的便捷函数；角色与层级不匹配时在构造期抛 ``ValueError``。"""

    return tuple(RoleBinding(scope=scope, role=role) for scope, role in scopes_and_roles)


def tenant_admin(tenant: str, subject: str) -> Principal:
    """测试/引导用：团队管理员主体。"""

    return Principal(
        subject=subject,
        kind=PrincipalKind.USER,
        bindings=(RoleBinding(scope=ResourceScope.tenant_scope(tenant), role=Role.TENANT_ADMIN),),
    )


def workspace_developer(
    tenant: str, project: str, workspace: str, subject: str
) -> Principal:
    """测试/引导用：某个人工作区的开发者（即所有者）。"""

    return Principal(
        subject=subject,
        kind=PrincipalKind.USER,
        bindings=(
            RoleBinding(
                scope=ResourceScope.workspace_scope(tenant, project, workspace, subject),
                role=Role.DEVELOPER,
            ),
        ),
    )


__all__ = [
    "Principal",
    "PrincipalKind",
    "RoleBinding",
    "bindings_for",
    "tenant_admin",
    "workspace_developer",
]
