"""本地开发者登录 API：Cookie、CSRF、Origin、模式隔离与会话撤销。"""

from __future__ import annotations

from typing import Annotated, Any, cast

import pytest
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, get_context, get_identity, require_csrf
from app.api.v3.local_auth import local_cookie_secure, register_local_login_routes
from app.errors import ChipDesignError
from app.security.auth_mode import AuthMode
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.local_account import LocalDeveloperAccount, hash_password
from app.security.local_token import LocalTokenService, MemoryLocalTokenStore
from app.security.scope import ResourceScope, Role
from app.security.session import MemorySessionStore, SessionService

FIXTURE_PASSWORD = "unit-test-password"
BASE_URL = "http://127.0.0.1:8001"


class _Authz:
    def principal(
        self,
        subject: str,
        *,
        kind: PrincipalKind,
        issuer: str = "",
        display_name: str | None = None,
    ) -> Principal:
        return Principal(
            subject=subject,
            kind=kind,
            issuer=issuer,
            display_name=display_name,
            bindings=(RoleBinding(scope=ResourceScope.tenant_scope("local"), role=Role.TENANT_ADMIN),),
        )


@pytest.fixture(scope="module")
def account() -> LocalDeveloperAccount:
    return LocalDeveloperAccount("xtp111", hash_password(FIXTURE_PASSWORD))


def _context(
    mode: AuthMode,
    account: LocalDeveloperAccount | None,
    *,
    sessions: SessionService | None = None,
) -> EnterpriseContext:
    return EnterpriseContext(
        settings=EnterpriseSettings(auth_mode=mode),
        database=cast(Any, None),
        directory=cast(Any, None),
        spaces=cast(Any, None),
        sessions=sessions or SessionService(MemorySessionStore()),
        authz=cast(Any, _Authz()),
        tokens=cast(Any, None),
        artifacts=cast(Any, None),
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=LocalTokenService(MemoryLocalTokenStore()),
        local_account=account,
    )


def _app(context: EnterpriseContext) -> FastAPI:
    app = FastAPI()
    register_local_login_routes(app)

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    @app.get("/api/v3/auth/session")
    def _session(identity: Annotated[Any, Depends(get_identity)]) -> dict[str, Any]:
        return {
            "subject": identity.principal.subject,
            "issuer": identity.principal.issuer,
            "via": identity.via,
            "csrf_token": None if identity.session is None else identity.session.csrf_token,
        }

    @app.post("/api/v3/protected")
    def _protected(identity: Annotated[Any, Depends(require_csrf)]) -> dict[str, str]:
        return {"subject": identity.principal.subject}

    app.dependency_overrides[get_context] = lambda: context
    return app


def _login(client: TestClient, *, username: str = "xtp111", password: str = FIXTURE_PASSWORD):
    return client.post(
        "/api/v3/auth/local/login",
        json={"username": username, "password": password},
        headers={"Origin": BASE_URL},
    )


def test_login_sets_non_secure_loopback_cookies_and_authenticates_session(
    account: LocalDeveloperAccount,
) -> None:
    with TestClient(_app(_context(AuthMode.LOCAL_TOKEN, account)), base_url=BASE_URL) as client:
        response = _login(client)

        assert response.status_code == 200
        assert response.json() == {"ok": True, "detail": "local_login_succeeded"}
        cookies = response.headers.get_list("set-cookie")
        assert len(cookies) == 2
        session_cookie = next(item for item in cookies if item.startswith("cda_session="))
        csrf_cookie = next(item for item in cookies if item.startswith("cda_csrf="))
        assert "HttpOnly" in session_cookie
        assert "Secure" not in session_cookie
        assert "HttpOnly" not in csrf_cookie
        assert "Secure" not in csrf_cookie
        assert all("SameSite=lax" in item and "Path=/api/v3" in item for item in cookies)

        session = client.get("/api/v3/auth/session")
        assert session.status_code == 200
        assert session.json()["subject"] == "user:local-admin"
        assert session.json()["issuer"] == "local"
        assert session.json()["via"] == "session"
        csrf = session.json()["csrf_token"]
        assert isinstance(csrf, str) and csrf

        assert client.post("/api/v3/protected").status_code == 401
        assert client.post("/api/v3/protected", headers={"X-CSRF-Token": "wrong"}).status_code == 401
        accepted = client.post("/api/v3/protected", headers={"X-CSRF-Token": csrf})
        assert accepted.status_code == 200
        assert accepted.json() == {"subject": "user:local-admin"}


@pytest.mark.parametrize(
    ("username", "password"),
    [("xtp111", "wrong"), ("missing-user", FIXTURE_PASSWORD), ("missing-user", "wrong")],
)
def test_wrong_credentials_return_uniform_401_without_cookies(
    account: LocalDeveloperAccount,
    username: str,
    password: str,
) -> None:
    with TestClient(_app(_context(AuthMode.LOCAL_TOKEN, account)), base_url=BASE_URL) as client:
        response = _login(client, username=username, password=password)

        assert response.status_code == 401
        assert response.json()["code"] == "AUTHENTICATION_REQUIRED"
        assert response.json()["message"] == "用户名或密码错误"
        assert response.headers.get_list("set-cookie") == []
        assert password not in response.text
        assert client.get("/api/v3/auth/session").status_code == 401


def test_unconfigured_local_login_is_not_available() -> None:
    with TestClient(_app(_context(AuthMode.LOCAL_TOKEN, None)), base_url=BASE_URL) as client:
        assert _login(client).status_code == 404


@pytest.mark.parametrize("mode", [AuthMode.OIDC, AuthMode.NONE])
def test_local_login_is_rejected_outside_local_token_mode(
    account: LocalDeveloperAccount,
    mode: AuthMode,
) -> None:
    with TestClient(_app(_context(mode, account)), base_url=BASE_URL) as client:
        assert _login(client).status_code == 409


def test_cross_origin_login_is_rejected_before_credentials_are_checked(
    account: LocalDeveloperAccount,
) -> None:
    with TestClient(_app(_context(AuthMode.LOCAL_TOKEN, account)), base_url=BASE_URL) as client:
        response = client.post(
            "/api/v3/auth/local/login",
            json={"username": "xtp111", "password": FIXTURE_PASSWORD},
            headers={"Origin": "https://evil.example"},
        )

        assert response.status_code == 422
        assert response.json()["code"] == "INVALID_REQUEST"
        assert response.headers.get_list("set-cookie") == []


def test_cli_login_without_origin_is_allowed(account: LocalDeveloperAccount) -> None:
    with TestClient(_app(_context(AuthMode.LOCAL_TOKEN, account)), base_url=BASE_URL) as client:
        response = client.post(
            "/api/v3/auth/local/login",
            json={"username": "xtp111", "password": FIXTURE_PASSWORD},
        )
        assert response.status_code == 200


def test_revoked_session_cannot_be_reused(account: LocalDeveloperAccount) -> None:
    sessions = SessionService(MemorySessionStore())
    context = _context(AuthMode.LOCAL_TOKEN, account, sessions=sessions)
    with TestClient(_app(context), base_url=BASE_URL) as client:
        assert _login(client).status_code == 200
        token = client.cookies.get("cda_session")
        assert token
        sessions.revoke(token)

        assert client.get("/api/v3/auth/session").status_code == 401


def _request(*, scheme: str, host: str) -> Request:
    return Request(
        {
            "type": "http",
            "scheme": scheme,
            "server": (host, 443 if scheme == "https" else 80),
            "path": "/api/v3/auth/local/login",
            "query_string": b"",
            "headers": [(b"host", host.encode("latin-1"))],
        }
    )


@pytest.mark.parametrize(
    ("mode", "scheme", "host", "secure"),
    [
        (AuthMode.LOCAL_TOKEN, "http", "127.0.0.1", False),
        (AuthMode.LOCAL_TOKEN, "http", "localhost", False),
        (AuthMode.LOCAL_TOKEN, "http", "192.0.2.10", True),
        (AuthMode.LOCAL_TOKEN, "https", "127.0.0.1", True),
        (AuthMode.OIDC, "http", "127.0.0.1", True),
        (AuthMode.NONE, "http", "127.0.0.1", True),
    ],
)
def test_cookie_secure_is_only_disabled_for_loopback_http_local_development(
    account: LocalDeveloperAccount,
    mode: AuthMode,
    scheme: str,
    host: str,
    secure: bool,
) -> None:
    context = _context(mode, account)
    assert local_cookie_secure(_request(scheme=scheme, host=host), context) is secure
