"""v3 依赖装配（A 批）：上下文、会话/服务令牌身份与 CSRF 校验。

身份解析由 ``CDA_AUTH_MODE`` 一处切换（阶段 2），三种模式共用同一套授权链：

* ``oidc``（默认，与历史一致）：请求带 ``Authorization: Bearer`` 时按**服务
  令牌**认证；否则读 ``cda_session`` Cookie 并解析服务端会话；都没有 → 401；
* ``local_token``：接受 Bearer 本地/服务令牌，也接受本地开发者登录签发的
  Cookie 会话；Cookie 会话与 OIDC 一样受 CSRF 门保护；
* ``none``：映射为隐式的本地用户，不读取任何凭据（单机/离线演示）。

授权一律交给 :class:`AuthorizationService`，依赖层只负责"你是谁"。
"""

from __future__ import annotations

import re
import ipaddress
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict

from app.api.v3.config import EnterpriseSettings
from app.errors import AuthenticationError, ConfigurationError
from app.persistence.identity_store import (
    MySQLDirectory,
    MySQLServiceTokenStore,
)
from app.persistence.legacy_store import LegacyRunMap
from app.persistence.platform_db import PlatformDatabase
from app.persistence.space_store import SpaceAdminStore
from app.security.auth_mode import LOCAL_SUBJECT_NONE, AuthMode
from app.security.authorization import AuthorizationService
from app.security.identity import Principal, PrincipalKind
from app.security.local_account import LocalDeveloperAccount
from app.security.local_token import LocalTokenService, looks_like_local_token
from app.security.oidc import OidcClient
from app.security.session import (
    CSRF_HEADER,
    SESSION_COOKIE,
    SessionRecord,
    SessionService,
)
from app.storage.artifact_store import ArtifactStore

CONTEXT_ATTR = "enterprise_context"

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{0,128}$")


@dataclass(frozen=True)
class EnterpriseContext:
    """v3 应用共享的服务集合；不含请求级用户状态。"""

    settings: EnterpriseSettings
    database: PlatformDatabase
    directory: MySQLDirectory
    spaces: SpaceAdminStore
    sessions: SessionService
    authz: AuthorizationService
    tokens: MySQLServiceTokenStore
    artifacts: ArtifactStore
    legacy: LegacyRunMap
    oidc: OidcClient | None
    local_tokens: LocalTokenService
    local_account: LocalDeveloperAccount | None = None
    identities: Any = None
    identity_config: Any = None
    models: Any = None


class Identity(BaseModel):
    """一次请求的已认证身份。"""

    model_config = ConfigDict(frozen=True)

    principal: Principal
    session: SessionRecord | None = None
    via: str = "session"
    instance_admin: bool = False
    auth_method: str = ""
    restricted: bool = False
    credential_id: str = ""

    @property
    def uses_cookie(self) -> bool:
        return self.session is not None

    @property
    def expires_at(self) -> datetime | None:
        return None if self.session is None else self.session.expires_at


def get_context(request: Request) -> EnterpriseContext:
    context = getattr(request.app.state, CONTEXT_ATTR, None)
    if not isinstance(context, EnterpriseContext):
        raise ConfigurationError("企业 v3 上下文未装配")
    return context


def request_id(request: Request) -> str:
    """只接受简单的请求 ID；非法字符一律丢弃，避免写进审计与日志时注入。"""

    raw = (request.headers.get("x-request-id") or "").strip()
    return raw if _REQUEST_ID_PATTERN.match(raw) else ""


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    token = value.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    return token


def get_identity(
    request: Request, context: EnterpriseContext = Depends(get_context)
) -> Identity:
    """按 ``CDA_AUTH_MODE`` 选择身份来源；三种模式共用下游授权与审计。"""

    mode = context.settings.auth_mode
    if mode in {AuthMode.NONE, AuthMode.LOCAL_TOKEN}:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            try:
                loopback_only = all(ipaddress.ip_address(part.strip()).is_loopback for part in forwarded.split(","))
            except ValueError:
                loopback_only = False
            if not loopback_only:
                raise AuthenticationError("开发认证不能通过边缘入口向非回环客户端开放")
    if mode is AuthMode.NONE:
        return _implicit_local_identity(context)
    if mode is AuthMode.LOCAL_TOKEN:
        return _local_token_identity(request, context)
    if context.identities:
        token = _bearer_token(request)
        if token is not None:
            principal = context.tokens.authenticate(token)
            return Identity(principal=principal, via="service_token", credential_id=context.tokens.token_id_for(token))
        principal, record, source, admin = context.identities.resolve(request.cookies.get(SESSION_COOKIE))
        if mode is AuthMode.LOCAL and source.method == "oidc":
            raise AuthenticationError("当前部署只允许 Local 身份")
        allowed = {"/api/v3/auth/password", "/api/v3/auth/logout", "/api/v3/auth/session"}
        recovery_paths = {"/api/v3/settings/identity/config", "/api/v3/settings/identity/oidc/disable",
                          "/api/v3/settings/identity/oidc/rollback", "/api/v3/settings/identity/policy"}
        if source.restricted and request.url.path not in allowed:
            raise AuthenticationError("必须先修改初始密码")
        if source.method == "recovery":
            from app.api.v3.auth import client_address
            if not source.client_ip or client_address(request, context.identities.env) != source.client_ip:
                raise AuthenticationError("恢复会话的客户地址发生变化")
        restoring_user = request.method == "POST" and request.url.path.startswith("/api/v3/settings/identity/recovery/users/")
        if source.method == "recovery" and request.url.path not in allowed | recovery_paths and not restoring_user:
            raise AuthenticationError("恢复会话不能访问工程或普通管理功能")
        return Identity(principal=principal, session=record, via="session", instance_admin=admin,
                        auth_method=source.method, restricted=source.restricted or source.method == "recovery")
    return _oidc_identity(request, context)


def _implicit_local_identity(context: EnterpriseContext) -> Identity:
    """``none`` 模式：隐式本地用户，凭据一律忽略。"""

    principal = context.authz.principal(
        LOCAL_SUBJECT_NONE,
        kind=PrincipalKind.USER,
        issuer="local",
        display_name="Local user",
    )
    return Identity(principal=principal, via="local")


def _local_token_identity(request: Request, context: EnterpriseContext) -> Identity:
    """``local_token`` 模式：Bearer 优先，其次本地开发者 Cookie 会话。"""

    token = _bearer_token(request)
    if token is None:
        return _session_identity(request, context, local_only=True)
    if looks_like_local_token(token):
        record = context.local_tokens.authenticate(token)
        principal = context.authz.principal(
            record.subject,
            kind=PrincipalKind.USER,
            issuer="local-token",
            display_name="Local administrator",
        )
        return Identity(principal=principal, via="local_token", auth_method="development")
    principal = context.tokens.authenticate(token)
    return Identity(principal=principal, via="service_token",
                    credential_id=context.tokens.token_id_for(token) if hasattr(context.tokens, "token_id_for") else "")


def _session_identity(
    request: Request, context: EnterpriseContext, *, local_only: bool = False
) -> Identity:
    """解析不透明会话 Cookie；本地模式只接受本地开发者会话。"""

    record = context.sessions.resolve(request.cookies.get(SESSION_COOKIE))
    if local_only and (record.issuer != "local" or record.kind is not PrincipalKind.USER):
        raise AuthenticationError("当前会话不是本地开发者会话")
    principal = context.authz.principal(
        record.subject,
        kind=record.kind,
        issuer=record.issuer,
        display_name=record.display_name,
    )
    return Identity(principal=principal, session=record, via="session", auth_method="development" if local_only else "")


def _oidc_identity(request: Request, context: EnterpriseContext) -> Identity:
    """``oidc`` 模式（历史路径）：服务令牌优先，其次 Cookie 会话。"""

    token = _bearer_token(request)
    if token is not None:
        principal = context.tokens.authenticate(token)
        return Identity(principal=principal, via="service_token",
                    credential_id=context.tokens.token_id_for(token) if hasattr(context.tokens, "token_id_for") else "")
    return _session_identity(request, context)


def require_csrf(
    request: Request,
    identity: Identity = Depends(get_identity),
    context: EnterpriseContext = Depends(get_context),
) -> Identity:
    """变更请求的 CSRF 门：只对 Cookie 会话生效（服务令牌无浏览器会话）。"""

    if identity.session is not None:
        context.sessions.verify_csrf(identity.session, request.headers.get(CSRF_HEADER))
    return identity


def require_session(identity: Identity = Depends(get_identity)) -> Identity:
    """需要"真人会话"的动作（例如登出、查看自己的 CSRF 令牌）。"""

    if identity.session is None:
        raise AuthenticationError("该操作需要浏览器会话，不接受服务令牌")
    return identity


__all__ = [
    "CONTEXT_ATTR",
    "EnterpriseContext",
    "Identity",
    "get_context",
    "get_identity",
    "request_id",
    "require_csrf",
    "require_session",
]
