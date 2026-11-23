"""本地模式的默认空间（阶段 2）：``none`` / ``local_token`` 共用的幂等初始化。

为什么需要：两种本地模式都没有 IdP 的组成员关系，隐式主体必须先有一个可执行
的工作区，授权链（目录成员关系）才有东西可查。这里只做"创建缺失项"，不覆盖
已有可见性、成员或其它团队的数据：

* 团队/项目用 ``create_*``（重复即 ``ConflictError``，视为已存在）；
* 工作区按 ID 复用，但**所有者必须一致**：同一个库先后被不同主体占用时直接
  失败，绝不把别人的工作区"接管"成本地管理员所有；
* 成员关系用 ``upsert_membership``，只提升该主体自己的绑定。
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass

from app.errors import ConfigurationError, ConflictError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.persistence.space_store import SpaceAdminStore
from app.security.auth_mode import (
    LOCAL_PROJECT,
    LOCAL_TENANT,
    AuthMode,
    local_subject,
    local_workspace_id,
)
from app.security.authorization import WorkspaceVisibility
from app.security.scope import ResourceScope, Role

TENANT_DISPLAY_NAME = "Local workspace"
PROJECT_DISPLAY_NAME = "Default project"
WORKSPACE_DISPLAY_NAME = "Local development"


@dataclass(frozen=True)
class LocalAccess:
    """本地模式启动后固定使用的隐式主体与默认工作区（只含结构化小数据）。"""

    subject: str
    scope: ResourceScope

    def describe(self) -> dict[str, str]:
        return {"subject": self.subject, "scope": self.scope.scope_key}


def ensure_local_access(database: PlatformDatabase, mode: AuthMode) -> LocalAccess:
    """创建（或复用）本地默认团队/项目/工作区，并保证隐式主体有角色绑定。"""

    subject = local_subject(mode)
    workspace_id = local_workspace_id(mode)
    if subject is None or workspace_id is None:
        raise ConfigurationError("ensure_local_access 只接受本地鉴权模式", mode=mode.value)
    store = SpaceAdminStore(database)
    tenant_scope = ResourceScope.tenant_scope(LOCAL_TENANT)
    with contextlib.suppress(ConflictError):
        store.create_tenant(LOCAL_TENANT, TENANT_DISPLAY_NAME)
    store.upsert_membership(subject, tenant_scope, Role.TENANT_ADMIN)
    project_scope = ResourceScope.project_scope(LOCAL_TENANT, LOCAL_PROJECT)
    with contextlib.suppress(ConflictError):
        store.create_project(LOCAL_TENANT, LOCAL_PROJECT, PROJECT_DISPLAY_NAME)
    store.upsert_membership(subject, project_scope, Role.PROJECT_ADMIN)
    with contextlib.suppress(ConflictError):
        store.create_workspace(
            LOCAL_TENANT,
            LOCAL_PROJECT,
            workspace_id,
            subject,
            WORKSPACE_DISPLAY_NAME,
            WorkspaceVisibility.PRIVATE,
        )
    try:
        scope = store.resolve_workspace(LOCAL_TENANT, LOCAL_PROJECT, workspace_id)
    except ResourceNotFoundError as exc:  # pragma: no cover - 仅数据库异常时触发
        raise ConfigurationError("本地默认工作区创建失败", scope=workspace_id) from exc
    if scope.owner != subject:
        raise ConfigurationError(
            "本地默认工作区已存在且所有者不是本地主体，拒绝接管",
            scope=scope.scope_key,
            owner=scope.owner,
        )
    store.upsert_membership(subject, scope, Role.DEVELOPER)
    return LocalAccess(subject=subject, scope=scope)


__all__ = ["LocalAccess", "ensure_local_access"]
