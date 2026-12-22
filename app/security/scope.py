"""企业空间作用域（A 批）。

三级空间：团队（tenant）→ 项目（project）→ 个人工作区（workspace）。

约定：

* 只有工作区级作用域可以承载可执行的 run；团队/项目级只承载成员关系、
  共享资产与配额策略；
* 作用域 ID 会进入企业 run_id 的命名空间以保证存储键唯一，但**授权一律以
  数据库归属为准**，任何代码不得从 run_id 反推权限；
* 作用域对象本身不可变，可作为事件、审计与 Artifact 外层身份的一部分。
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.errors import InvalidRequestError

#: 作用域 ID 上限 24：三个 ID 加 attempt 标记后仍要放进 128 字符的 run_id。
SCOPE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")

#: 主体标识：``user:<idp sub>`` 或 ``service:<服务主体名>``。
SUBJECT_PATTERN = re.compile(r"^(user|service):[A-Za-z0-9][A-Za-z0-9._:@-]{0,119}$")

#: ``ArtifactRef.run_id`` 的上限；企业 run_id 必须同样放得下。
MAX_ARTIFACT_RUN_ID = 128

#: 原始 run_id 由 v2 生成（``v2-<UTC>-<8 hex>``），这里只限制字符与长度。
_BASE_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class ResourceLevel(StrEnum):
    """作用域层级。"""

    TENANT = "tenant"
    PROJECT = "project"
    WORKSPACE = "workspace"


class Role(StrEnum):
    """平台角色；权限随绑定所在层级收窄。"""

    VIEWER = "viewer"
    AUDITOR = "auditor"
    DEVELOPER = "developer"
    PROJECT_ADMIN = "project_admin"
    TENANT_ADMIN = "tenant_admin"


ROLE_RANK: dict[Role, int] = {
    Role.VIEWER: 0,
    Role.AUDITOR: 0,
    Role.DEVELOPER: 1,
    Role.PROJECT_ADMIN: 2,
    Role.TENANT_ADMIN: 3,
}

#: 每个层级允许绑定的角色：tenant_admin 只能是团队级，project_admin 不能落到个人工作区。
ALLOWED_ROLES: dict[ResourceLevel, frozenset[Role]] = {
    ResourceLevel.TENANT: frozenset(set(Role) - {Role.AUDITOR}),
    ResourceLevel.PROJECT: frozenset({Role.VIEWER, Role.DEVELOPER, Role.PROJECT_ADMIN}),
    ResourceLevel.WORKSPACE: frozenset({Role.VIEWER, Role.AUDITOR, Role.DEVELOPER}),
}


def role_at_least(role: Role | None, required: Role) -> bool:
    """``role`` 是否达到 ``required`` 等级（None 表示没有任何绑定）。"""

    if role is None:
        return False
    if required is Role.AUDITOR:
        return role is Role.AUDITOR
    return ROLE_RANK[role] >= ROLE_RANK[required]


def _scope_id(value: str, *, field: str) -> str:
    candidate = (value or "").strip().lower()
    if not SCOPE_ID_PATTERN.match(candidate):
        raise ValueError(
            f"{field} 必须是 1..24 位小写字母/数字/下划线/连字符，且以字母或数字开头"
        )
    return candidate


class ResourceScope(BaseModel):
    """一个不可变的空间作用域。

    ``level`` 与字段一致性在构造期强校验：团队级不得带 project，项目级不得带
    workspace，工作区级必须同时有 project、workspace 与 owner。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    level: ResourceLevel
    tenant: str
    project: str | None = None
    workspace: str | None = None
    owner: str | None = None

    @field_validator("tenant")
    @classmethod
    def _check_tenant(cls, value: str) -> str:
        return _scope_id(value, field="tenant")

    @field_validator("project", "workspace")
    @classmethod
    def _check_optional_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _scope_id(value, field="project/workspace")

    @field_validator("owner")
    @classmethod
    def _check_owner(cls, value: str | None) -> str | None:
        if value is None:
            return None
        candidate = value.strip()
        if not SUBJECT_PATTERN.match(candidate):
            raise ValueError("owner 必须是 user:/service: 形式的主体标识")
        return candidate

    @model_validator(mode="after")
    def _check_level(self) -> ResourceScope:
        if self.level is ResourceLevel.TENANT:
            if self.project is not None or self.workspace is not None or self.owner is not None:
                raise ValueError("团队级作用域不得携带 project/workspace/owner")
        elif self.level is ResourceLevel.PROJECT:
            if self.project is None or self.workspace is not None or self.owner is not None:
                raise ValueError("项目级作用域必须只有 project")
        else:
            if self.project is None or self.workspace is None or self.owner is None:
                raise ValueError("工作区级作用域必须同时有 project、workspace 与 owner")
        return self

    # ------------------------------------------------------------------ 工厂

    @classmethod
    def tenant_scope(cls, tenant: str) -> ResourceScope:
        return cls(level=ResourceLevel.TENANT, tenant=tenant)

    @classmethod
    def project_scope(cls, tenant: str, project: str) -> ResourceScope:
        return cls(level=ResourceLevel.PROJECT, tenant=tenant, project=project)

    @classmethod
    def workspace_scope(
        cls, tenant: str, project: str, workspace: str, owner: str
    ) -> ResourceScope:
        return cls(
            level=ResourceLevel.WORKSPACE,
            tenant=tenant,
            project=project,
            workspace=workspace,
            owner=owner,
        )

    # ------------------------------------------------------------------ 关系

    @property
    def executable(self) -> bool:
        """只有工作区级作用域承载可执行 run。"""

        return self.level is ResourceLevel.WORKSPACE

    @property
    def scope_key(self) -> str:
        """数据库唯一键：``tenant/project/workspace``（缺省段为空字符串）。"""

        return f"{self.tenant}/{self.project or ''}/{self.workspace or ''}"

    def ancestor_keys(self) -> tuple[str, ...]:
        """自身与全部祖先的 scope_key，用于一次查询取出所有相关成员关系。"""

        keys = [self.tenant + "//"]
        if self.project is not None:
            keys.append(f"{self.tenant}/{self.project}/")
        if self.workspace is not None:
            keys.append(self.scope_key)
        return tuple(keys)

    def covers(self, other: ResourceScope) -> bool:
        """本作用域是否覆盖 ``other``（沿层级向下包含）。"""

        if self.tenant != other.tenant:
            return False
        if self.project is not None and self.project != other.project:
            return False
        return self.workspace is None or self.workspace == other.workspace

    def describe(self) -> dict[str, object]:
        return {
            "level": self.level.value,
            "tenant": self.tenant,
            "project": self.project,
            "workspace": self.workspace,
            "owner": self.owner,
        }


def scoped_run_id(scope: ResourceScope, base_run_id: str, *, attempt: int = 1) -> str:
    """把工作区作用域与 attempt 编进 run_id，保证存储键跨租户唯一。

    这只是命名空间，不是授权依据：读取时仍必须由平台表确认该 run 属于当前
    作用域与主体。
    """

    if not scope.executable:
        raise InvalidRequestError("只有工作区作用域可以承载可执行 run")
    if not 1 <= attempt <= 999:
        raise InvalidRequestError("attempt 必须在 1..999 之间", attempt=attempt)
    if not _BASE_RUN_ID_PATTERN.match(base_run_id or ""):
        raise InvalidRequestError("base run_id 非法", base_run_id=base_run_id)
    token = f"{scope.tenant}.{scope.project}.{scope.workspace}.a{attempt}.{base_run_id}"
    if len(token) > MAX_ARTIFACT_RUN_ID:
        raise InvalidRequestError(
            "企业 run_id 超出 128 字符上限", length=len(token), limit=MAX_ARTIFACT_RUN_ID
        )
    return token


__all__ = [
    "ALLOWED_ROLES",
    "MAX_ARTIFACT_RUN_ID",
    "ROLE_RANK",
    "ResourceLevel",
    "ResourceScope",
    "Role",
    "SCOPE_ID_PATTERN",
    "SUBJECT_PATTERN",
    "role_at_least",
    "scoped_run_id",
]
