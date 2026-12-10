"""统一鉴权分发（阶段 2）：none / local_token / oidc 三种模式的请求级行为。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

import pytest
from starlette.requests import Request

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, get_identity, require_csrf
from app.errors import AuthenticationError
from app.security.auth_mode import AuthMode
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.local_token import LocalTokenService, MemoryLocalTokenStore
from app.security.scope import ResourceScope, Role
from app.security.session import MemorySessionStore, SessionService

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


class _Authz:
    """目录替身：按 subject 装配与本地默认工作区一致的绑定。"""

    def principal(
        self,
        subject: str,
        *,
        kind: PrincipalKind,
        issuer: str = "",
        display_name: str | None = None,
    ) -> Principal:
        scope = ResourceScope.tenant_scope("local")
        return Principal(
            subject=subject,
            kind=kind,
            issuer=issuer,
            display_name=display_name,
            bindings=(RoleBinding(scope=scope, role=Role.TENANT_ADMIN),),
        )


class _ServiceTokens:
    """服务令牌替身：只认固定明文，避免为单测引入 MySQL。"""

    def __init__(self, *, token: str = "service-token-ok") -> None:
        self._token = token

    def authenticate(self, token: str) -> Principal:
        if token != self._token:
            raise AuthenticationError("服务令牌无效")
        return Principal(
            subject="service:ci",
            kind=PrincipalKind.SERVICE,
            issuer="service-token",
            bindings=(
                RoleBinding(scope=ResourceScope.tenant_scope("local"), role=Role.TENANT_ADMIN),
            ),
        )


def _request(*, headers: dict[str, str] | None = None) -> Request:
    raw = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in (headers or {}).items()
    ]
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v3/auth/session",
            "query_string": b"",
            "headers": raw,
        }
    )


def _context(
    mode: AuthMode,
    *,
    sessions: SessionService | None = None,
    tokens: Any = None,
    local_tokens: LocalTokenService | None = None,
) -> EnterpriseContext:
    return EnterpriseContext(
        settings=EnterpriseSettings(auth_mode=mode),
        database=cast(Any, None),
        directory=cast(Any, None),
        spaces=cast(Any, None),
        sessions=sessions or SessionService(MemorySessionStore()),
        authz=cast(Any, _Authz()),
        tokens=cast(Any, tokens or _ServiceTokens()),
        artifacts=cast(Any, None),
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=local_tokens or LocalTokenService(MemoryLocalTokenStore(), clock=lambda: NOW),
    )


# --------------------------------------------------------------------------- none


def test_none_mode_maps_requests_to_the_local_user_without_credentials() -> None:
    context = _context(AuthMode.NONE)
    identity = get_identity(_request(), context)
    assert identity.via == "local"
    assert identity.principal.subject == "user:local"
    assert identity.session is None
    assert identity.expires_at is None
    # 即便请求带着无关的 Bearer，也不会被当成凭据（不产生第二种身份）。
    again = get_identity(_request(headers={"authorization": "Bearer whatever"}), context)
    assert again.principal.subject == "user:local"


def test_none_mode_has_no_csrf_gate_because_there_is_no_cookie() -> None:
    context = _context(AuthMode.NONE)
    request = _request()
    identity = get_identity(request, context)
    assert require_csrf(request, identity, context) is identity


# --------------------------------------------------------------------------- local_token


def test_local_token_mode_requires_bearer_or_local_session_cookie() -> None:
    with pytest.raises(AuthenticationError):
        get_identity(_request(), _context(AuthMode.LOCAL_TOKEN))


def test_local_token_mode_authenticates_once_then_rejects_replay() -> None:
    local_tokens = LocalTokenService(MemoryLocalTokenStore(), clock=lambda: NOW)
    issued = local_tokens.issue("user:local-admin", one_time=True, ttl_s=3600)
    context = _context(
        AuthMode.LOCAL_TOKEN,
        tokens=cast(Any, _ServiceTokens()),
        local_tokens=local_tokens,
    )
    headers = {"authorization": f"Bearer {issued.token}"}

    identity = get_identity(_request(headers=headers), context)
    assert identity.via == "local_token"
    assert identity.principal.subject == "user:local-admin"
    assert identity.session is None

    with pytest.raises(AuthenticationError):
        get_identity(_request(headers=headers), context)


def test_local_token_mode_falls_back_to_service_tokens() -> None:
    identity = get_identity(
        _request(headers={"authorization": "Bearer service-token-ok"}),
        _context(AuthMode.LOCAL_TOKEN),
    )
    assert identity.via == "service_token"
    assert identity.principal.kind is PrincipalKind.SERVICE


def test_local_token_mode_accepts_local_developer_cookie_sessions() -> None:
    sessions = SessionService(MemorySessionStore(), clock=lambda: NOW)
    principal = _Authz().principal(
        "user:local-admin", kind=PrincipalKind.USER, issuer="local", display_name="xtp111"
    )
    issued = sessions.issue(principal)
    context = _context(AuthMode.LOCAL_TOKEN, sessions=sessions)
    request = _request(headers={"cookie": f"cda_session={issued.token}"})

    identity = get_identity(request, context)
    assert identity.via == "session"
    assert identity.principal.subject == "user:local-admin"
    assert identity.principal.issuer == "local"
    assert identity.uses_cookie

    with pytest.raises(AuthenticationError):
        require_csrf(request, identity, context)
    accepted = _request(
        headers={
            "cookie": f"cda_session={issued.token}",
            "x-csrf-token": issued.csrf_token,
        }
    )
    assert require_csrf(accepted, identity, context) is identity

    sessions.revoke(issued.token)
    with pytest.raises(AuthenticationError):
        get_identity(request, context)


def test_local_token_mode_rejects_oidc_sessions() -> None:
    sessions = SessionService(MemorySessionStore(), clock=lambda: NOW)
    principal = _Authz().principal("user:alice", kind=PrincipalKind.USER, issuer="https://idp")
    issued = sessions.issue(principal)

    with pytest.raises(AuthenticationError):
        get_identity(
            _request(headers={"cookie": f"cda_session={issued.token}"}),
            _context(AuthMode.LOCAL_TOKEN, sessions=sessions),
        )


def test_local_token_mode_does_not_fall_back_to_cookie_for_invalid_bearer() -> None:
    sessions = SessionService(MemorySessionStore(), clock=lambda: NOW)
    principal = _Authz().principal(
        "user:local-admin", kind=PrincipalKind.USER, issuer="local"
    )
    issued = sessions.issue(principal)

    with pytest.raises(AuthenticationError):
        get_identity(
            _request(
                headers={
                    "authorization": "Bearer invalid",
                    "cookie": f"cda_session={issued.token}",
                }
            ),
            _context(AuthMode.LOCAL_TOKEN, sessions=sessions),
        )


# --------------------------------------------------------------------------- oidc


def test_oidc_mode_keeps_the_cookie_session_path() -> None:
    sessions = SessionService(MemorySessionStore(), clock=lambda: NOW)
    principal = _Authz().principal("user:alice", kind=PrincipalKind.USER, issuer="https://idp")
    issued = sessions.issue(principal)
    context = _context(AuthMode.OIDC, sessions=sessions)
    request = _request(headers={"cookie": f"cda_session={issued.token}"})

    identity = get_identity(request, context)
    assert identity.via == "session"
    assert identity.principal.subject == "user:alice"
    assert identity.uses_cookie

    with pytest.raises(AuthenticationError):
        require_csrf(request, identity, context)  # 缺 X-CSRF-Token
    # 正确令牌通过
    ok = _request(
        headers={
            "cookie": f"cda_session={issued.token}",
            "x-csrf-token": issued.csrf_token,
        }
    )
    assert require_csrf(ok, identity, context) is identity


def test_oidc_mode_still_accepts_service_tokens() -> None:
    identity = get_identity(
        _request(headers={"authorization": "Bearer service-token-ok"}),
        _context(AuthMode.OIDC),
    )
    assert identity.via == "service_token"
    assert identity.session is None


def test_oidc_mode_without_credentials_is_401() -> None:
    with pytest.raises(AuthenticationError):
        get_identity(_request(), _context(AuthMode.OIDC))
