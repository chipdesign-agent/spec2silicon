"""平台初始化（A 批）：创建首个团队/项目/工作区与团队管理员。

这是**正式模块**，不是一次性脚本；由部署方在受控环境调用一次，之后通过
``/api/v3`` 管理成员与空间。

安全约束：

* 只有出现在 ``CDA_PLATFORM_BOOTSTRAP_ADMINS``（逗号分隔 subject）里的主体
  才能被授予 ``tenant_admin``；未配置时拒绝初始化，避免任何人自封管理员；
* 幂等：团队/项目/工作区已存在时复用，不覆盖已有成员或可见性；
* 不创建密码、不接受 LDAP 凭据：管理员身份来自 OIDC 的 ``sub``。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from app.errors import AccessDeniedError, ConfigurationError, ConflictError
from app.observability.logging import get_logger
from app.persistence.platform_db import PlatformDatabase
from app.persistence.space_store import SpaceAdminStore, default_workspace_owner
from app.security.authorization import WorkspaceVisibility
from app.security.scope import ResourceScope, Role

logger = get_logger("security.bootstrap")

BOOTSTRAP_ADMINS_ENV = "CDA_PLATFORM_BOOTSTRAP_ADMINS"


@dataclass(frozen=True)
class BootstrapResult:
    tenant: ResourceScope
    project: ResourceScope | None
    workspace: ResourceScope | None
    admin_subject: str

    def describe(self) -> dict[str, object]:
        return {
            "tenant": self.tenant.scope_key,
            "project": None if self.project is None else self.project.scope_key,
            "workspace": None if self.workspace is None else self.workspace.scope_key,
            "admin_subject": self.admin_subject,
        }


def allowed_bootstrap_admins(env: Mapping[str, str] | None = None) -> frozenset[str]:
    source = os.environ if env is None else env
    raw = (source.get(BOOTSTRAP_ADMINS_ENV) or "").strip()
    if not raw:
        return frozenset()
    return frozenset(item.strip() for item in raw.split(",") if item.strip())


def bootstrap_tenant(
    database: PlatformDatabase,
    *,
    tenant: str,
    display_name: str,
    admin_subject: str,
    project: str | None = None,
    project_name: str | None = None,
    workspace: str | None = None,
    workspace_name: str | None = None,
    env: Mapping[str, str] | None = None,
) -> BootstrapResult:
    """初始化一个团队（可选项目与个人工作区）并把管理员加入团队级。"""

    admins = allowed_bootstrap_admins(env)
    if admin_subject not in admins:
        raise AccessDeniedError(
            "该主体不在平台初始化白名单中",
            env=BOOTSTRAP_ADMINS_ENV,
        )
    default_workspace_owner(admin_subject)
    if workspace is not None and project is None:
        raise ConfigurationError("创建工作区时必须同时提供 project")
    store = SpaceAdminStore(database)
    tenant_scope = ResourceScope.tenant_scope(tenant)
    _ensure_tenant(store, tenant_scope, display_name)
    store.upsert_membership(admin_subject, tenant_scope, Role.TENANT_ADMIN)
    project_scope: ResourceScope | None = None
    if project is not None:
        project_scope = ResourceScope.project_scope(tenant, project)
        _ensure_project(store, tenant, project, project_name or project)
        store.upsert_membership(admin_subject, project_scope, Role.PROJECT_ADMIN)
    workspace_scope: ResourceScope | None = None
    if workspace is not None and project is not None:
        workspace_scope = ResourceScope.workspace_scope(tenant, project, workspace, admin_subject)
        _ensure_workspace(
            store,
            workspace_scope,
            workspace_name or workspace,
            WorkspaceVisibility.PRIVATE,
        )
        store.upsert_membership(admin_subject, workspace_scope, Role.DEVELOPER)
    logger.info(
        "platform bootstrap completed",
        extra={"tenant": tenant, "admin": admin_subject},
    )
    return BootstrapResult(
        tenant=tenant_scope,
        project=project_scope,
        workspace=workspace_scope,
        admin_subject=admin_subject,
    )


def _ensure_tenant(store: SpaceAdminStore, scope: ResourceScope, name: str) -> None:
    try:
        store.create_tenant(scope.tenant, name)
    except ConflictError:
        return


def _ensure_project(store: SpaceAdminStore, tenant: str, project: str, name: str) -> None:
    try:
        store.create_project(tenant, project, name)
    except ConflictError:
        return


def _ensure_workspace(
    store: SpaceAdminStore,
    scope: ResourceScope,
    name: str,
    visibility: WorkspaceVisibility,
) -> None:
    try:
        store.create_workspace(
            scope.tenant,
            scope.project or "",
            scope.workspace or "",
            scope.owner or "",
            name,
            visibility,
        )
    except ConflictError:
        return


__all__ = [
    "BOOTSTRAP_ADMINS_ENV",
    "BootstrapResult",
    "allowed_bootstrap_admins",
    "bootstrap_tenant",
]
