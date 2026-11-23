"""v3 依赖装配（A 批）：上下文、会话/服务令牌身份与 CSRF 校验。

认证顺序：

1. 请求带 ``Authorization: Bearer`` 时按**服务令牌**认证；令牌无 Cookie，
   因此不做 CSRF 校验；
2. 否则读 ``cda_session`` Cookie，解析服务端会话，再按目录重新装配角色绑定
   （撤权在下一个请求立即生效）；
3. 两者都没有 → 401。

授权一律交给 :class:`AuthorizationService`，依赖层只负责"你是谁"。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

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
from app.security.authorization import AuthorizationService
from app.security.identity import Principal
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


class Identity(BaseModel):
    """一次请求的已认证身份。"""

    model_config = ConfigDict(frozen=True)

    principal: Principal
    session: SessionRecord | None = None
    via: str = "session"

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
    token = _bearer_token(request)
    if token is not None:
        principal = context.tokens.authenticate(token)
        return Identity(principal=principal, via="service_token")
    record = context.sessions.resolve(request.cookies.get(SESSION_COOKIE))
    principal = context.authz.principal(
        record.subject,
        kind=record.kind,
        issuer=record.issuer,
        display_name=record.display_name,
    )
    return Identity(principal=principal, session=record, via="session")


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
