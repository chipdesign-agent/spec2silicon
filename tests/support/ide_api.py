"""IDE v1 路由单测共用的应用外壳。

只装三样东西：真实 :class:`AuthorizationService`（鉴权与审计链不能是假的）、
固定身份/作用域、``ChipDesignError → HTTP`` 的异常映射。
域服务一律由调用方注入 Mock，本模块不碰任何存储，也不执行 EDA。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.api.v3.ide_contract import IDE_MEDIA_TYPE
from app.errors import ChipDesignError
from app.security.authorization import (
    Action,
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ALLOWED_ROLES, ResourceLevel, ResourceScope, Role

ACTOR = "user:ide"
BASE = "/api/v3/workspaces/acme/chip/main"
TENANT, PROJECT, WORKSPACE = "acme", "chip", "main"

#: 分页游标签名密钥：IDE 契约要求 key ≥ 32 字节。
CURSOR_KEY = b"i" * 32


def workspace_scope(actor: str = ACTOR) -> ResourceScope:
    return ResourceScope.workspace_scope(TENANT, PROJECT, WORKSPACE, actor)


def binding_scope(target: ResourceScope, role: Role) -> ResourceScope:
    """把角色放在它真正允许的层级上。

    目录模型里 ``project_admin`` 不能绑在 workspace 级（见 ``ALLOWED_ROLES``），
    但 ``role_in`` 会沿覆盖关系向下生效——所以测试身份与真实生产一样，
    管理员绑定在项目上，操作仍然通过工作区 URL。
    """

    if role in ALLOWED_ROLES[target.level]:
        return target
    if role in ALLOWED_ROLES[ResourceLevel.PROJECT]:
        return ResourceScope.project_scope(target.tenant, target.project)
    return ResourceScope.tenant_scope(target.tenant)


class AuditDirectory:
    """假目录，但审计事件照单全收：路由测试要断言「写了什么」。

    角色与身份上的绑定保持一致：可见性判定可能看目录也可能看 principal，
    两边给不同角色会让「403 还是 404」变成测试里的偶然。
    """

    def __init__(self, scope: ResourceScope, actor: str = ACTOR,
                 role: Role = Role.DEVELOPER) -> None:
        self._scope = scope
        self._actor = actor
        self._role = role
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        if subject != self._actor:
            return ()
        return (RoleBinding(scope=binding_scope(self._scope, self._role), role=self._role),)

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return WorkspaceVisibility.PRIVATE if scope == self._scope else None

    def scope_exists(self, scope: ResourceScope) -> bool:
        return scope == self._scope

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)

    def actions(self) -> list[Action]:
        return [event.action for event in self.events]


class _Spaces:
    def __init__(self, scope: ResourceScope) -> None:
        self._scope = scope

    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        assert (tenant, project, workspace) == (TENANT, PROJECT, WORKSPACE)
        return self._scope


@contextmanager
def ide_client(
    app: FastAPI, *, role: Role = Role.DEVELOPER, scope: ResourceScope | None = None,
    actor: str = ACTOR,
) -> Iterator[tuple[TestClient, AuditDirectory]]:
    """把已经 ``register_*`` 好的应用接上身份与异常映射。

    ``role`` 同时作用于 principal 与目录绑定；能不能写由
    :class:`AuthorizationService` 按 ``MIN_ROLE`` 真实判定，不在这里伪造。
    """

    target = workspace_scope(actor) if scope is None else scope
    directory = AuditDirectory(target, actor, role)
    context = EnterpriseContext(
        settings=EnterpriseSettings(), database=cast(Any, None), directory=cast(Any, directory),
        spaces=cast(Any, _Spaces(target)), sessions=cast(Any, None),
        authz=AuthorizationService(directory), tokens=cast(Any, None), artifacts=cast(Any, None),
        legacy=cast(Any, None), oidc=None, local_tokens=cast(Any, None),
    )
    principal = Principal(
        subject=actor, kind=PrincipalKind.USER, issuer="https://idp",
        bindings=(RoleBinding(scope=binding_scope(target, role), role=role),),
    )

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(principal=principal, via="local")
    with TestClient(app) as client:
        # IDE 路由走显式媒体类型协商：不带 Accept 一律 406，默认头模拟真实 IDE 客户端。
        # 单条请求仍可传自己的 Accept 来验证旧契约或 406。
        client.headers["Accept"] = IDE_MEDIA_TYPE
        yield client, directory


def etag_of(response: TestClient | Any) -> str | None:  # pragma: no cover - 只为类型可读
    return response.headers.get("etag")


__all__ = [
    "ACTOR",
    "BASE",
    "CURSOR_KEY",
    "AuditDirectory",
    "binding_scope",
    "etag_of",
    "ide_client",
    "workspace_scope",
]
