"""交互式认证路由；不保存 IdP Token，不授予工程超级用户。"""

from __future__ import annotations

import ipaddress
import secrets

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.responses import RedirectResponse, JSONResponse
from pydantic import BaseModel, SecretStr, Field

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, require_csrf
from app.api.v3.local_auth import LocalLoginRequest, local_cookie_secure
from app.api.v3.schemas import RoleView, SessionViewV3, SimpleOk
from app.errors import AccessDeniedError, AuthenticationError, ChipDesignError, ConfigurationError, InvalidRequestError
from app.security.auth_mode import AuthMode
from app.security.identity import PrincipalKind
from app.security.oidc import subject_for_claims
from app.security.password_codec import password_matches
from app.security.session import (
    LOGIN_STATE_COOKIE,
    SESSION_COOKIE,
    clear_csrf_cookie_kwargs,
    clear_login_state_cookie_kwargs,
    clear_session_cookie_kwargs,
    csrf_cookie_kwargs,
    hash_session_token,
    login_state_cookie_kwargs,
    session_cookie_kwargs,
)


def cookie_session(response, issued, *, secure: bool = True):
    response.set_cookie(value=issued.token, **session_cookie_kwargs(max_age=int((issued.record.expires_at-issued.record.created_at).total_seconds()), secure=secure))
    response.set_cookie(value=issued.csrf_token, **csrf_cookie_kwargs(max_age=int((issued.record.expires_at-issued.record.created_at).total_seconds()), secure=secure))


def client_address(request: Request, env) -> str:
    peer = request.client.host if request.client else ""
    trusted = [ipaddress.ip_network(item.strip()) for item in env.get("CDA_TRUSTED_PROXY_CIDRS", "").split(",") if item.strip()]
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        if not peer or not any(ipaddress.ip_address(peer) in net for net in trusted):
            raise AccessDeniedError("转发头来源不可信")
        hops = [part.strip() for part in forwarded.split(",")]
        # 从已信任右侧代理链向左剥离；不能直接信任客户端可伪造的第一段。
        for hop in reversed(hops):
            value = ipaddress.ip_address(hop)
            peer = str(value)
            if not any(value in net for net in trusted):
                break
    return peer


def require_origin(request: Request, base: str) -> None:
    origin = request.headers.get("origin")
    if origin and origin != base:
        raise InvalidRequestError("登录请求来源与部署公共地址不一致")


class PasswordChange(BaseModel):
    current_password: SecretStr = Field(min_length=1, max_length=1024)
    new_password: SecretStr = Field(min_length=12, max_length=1024)


class PasswordProof(BaseModel):
    password: SecretStr = Field(min_length=1, max_length=1024)


def register_auth_routes(app: FastAPI) -> None:
    @app.get("/api/v3/auth/methods")
    def methods(context: EnterpriseContext = Depends(get_context)):
        if context.identities:
            try:
                local, sso = context.identities.available()
                return {"local": local, "sso": sso and context.settings.auth_mode is AuthMode.OIDC, "development": False}
            except ConfigurationError:
                return {"local": False, "sso": False, "development": False}
        return {"local": context.local_account is not None, "sso": context.oidc is not None,
                "development": context.settings.auth_mode in {AuthMode.NONE, AuthMode.LOCAL_TOKEN}}

    @app.get("/api/v3/auth/login")
    def login(request: Request, return_to: str = Query(default="/projects", max_length=512), context: EnterpriseContext = Depends(get_context)):
        if context.identity_config:
            if context.settings.auth_mode is not AuthMode.OIDC:
                raise ConfigurationError("当前部署未启用 OIDC")
            context.identities.limit("oidc-login:" + client_address(request, context.identities.env), 30, 300)
            authorization, _ = context.identity_config.begin(return_to)
        else:
            if not context.oidc:
                raise ConfigurationError("当前部署未启用 OIDC")
            authorization = context.oidc.begin_login(return_to)
        response = RedirectResponse(authorization.url, status_code=302)
        response.set_cookie(value=authorization.state, **login_state_cookie_kwargs())
        return response

    @app.get("/api/v3/auth/callback")
    def callback(request: Request, code: str = Query(default="", max_length=4096), state: str = Query(default="", max_length=512),
                 error: str = Query(default="", max_length=256), context: EnterpriseContext = Depends(get_context)):
        cookie = request.cookies.get(LOGIN_STATE_COOKIE) or ""
        if not state or not cookie or not secrets.compare_digest(cookie.encode("utf-8"), state.encode("utf-8")):
            raise InvalidRequestError("登录 state Cookie 缺失或不匹配")
        try:
            if context.identity_config:
                result, metadata = context.identity_config.complete(state, code, test=False, error=bool(error), session_hash=hash_session_token(request.cookies.get(SESSION_COOKIE, "")))
                if metadata["purpose"] == "reauth":
                    context.identity_config.finish_reauthentication(result, metadata)
                    response = RedirectResponse("/settings/identity?reauthenticated=1", status_code=303)
                    response.delete_cookie(LOGIN_STATE_COOKIE, path="/api/v3/auth", secure=True, httponly=True, samesite="lax")
                    return response
                user = context.identities.external_user(result.claims.iss, result.claims.sub, result.claims.display_name)
                # 签发前在策略锁下再次确认 epoch，避免回调跨版本创建有效会话。
                issued = context.identities.issue(user, "oidc", issuer=result.claims.iss, version=metadata["version"], expected_epoch=metadata["epoch"], bindings=result.bindings, auth_time=result.claims.auth_time)
            else:
                if not context.oidc:
                    raise ConfigurationError("企业 OIDC 未配置")
                result = context.oidc.complete_login(code, state)
                subject = subject_for_claims(result.claims.iss, result.claims.sub)
                context.spaces.replace_idp_bindings(subject, result.bindings)
                principal = context.authz.principal(subject, kind=PrincipalKind.USER, issuer=result.claims.iss, display_name=result.claims.display_name)
                issued = context.sessions.issue(principal)
            from app.security.access_settings import record_browser
            record_browser(context, issued.record.token_hash, request.headers.get("user-agent", ""))
            response = RedirectResponse(result.return_to or "/projects", status_code=303)
            cookie_session(response, issued)
        except ChipDesignError:
            if context.identities:
                with context.identities.repository.transaction() as tx:
                    context.identities.audit(tx, "login", "unknown", outcome="denied", target="oidc")
            response = RedirectResponse("/login?error=sso_failed", status_code=303)
        response.delete_cookie(**{key: value for key, value in clear_login_state_cookie_kwargs().items() if key != "max_age"})
        return response

    @app.post("/api/v3/auth/logout", response_model=SimpleOk)
    def logout(request: Request, response: Response, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        context.sessions.revoke(request.cookies.get(SESSION_COOKIE))
        secure = local_cookie_secure(request, context)
        for kwargs in (clear_session_cookie_kwargs(secure=secure), clear_csrf_cookie_kwargs(secure=secure)):
            response.delete_cookie(**{key: value for key, value in kwargs.items() if key != "max_age"})
        if context.identities:
            with context.identities.repository.transaction() as tx:
                context.identities.audit(tx, "logout", identity.principal.subject)
        return SimpleOk(detail="session_revoked" if identity.session else "no_session")

    @app.get("/api/v3/auth/session", response_model=SessionViewV3)
    def session(identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        from app.api.v3.app import _spaces
        principal = identity.principal
        return SessionViewV3(subject=principal.subject, kind=principal.kind, display_name=principal.display_name,
                             issuer=principal.issuer, via=identity.via, expires_at=identity.expires_at,
                             csrf_token=identity.session.csrf_token if identity.session else None,
                             roles=[RoleView.from_scope(item.scope, item.role) for item in principal.bindings],
                             spaces=[] if identity.restricted else _spaces(principal, context), instance_admin=identity.instance_admin,
                             auth_method=identity.auth_method, restricted=identity.restricted)

    @app.post("/api/v3/auth/password")
    def password(payload: PasswordChange, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        if not context.identities or not identity.session:
            raise AuthenticationError("需要企业用户会话")
        context.identities.change_password(identity.session.token_hash, payload.current_password.get_secret_value(), payload.new_password.get_secret_value())
        return {"detail": "password_changed_sign_in_again"}

    @app.post("/api/v3/auth/reauthenticate")
    def reauthenticate(payload: PasswordProof, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        if not context.identities or not identity.session:
            raise AuthenticationError("需要企业用户会话")
        context.identities.reauthenticate(identity.session.token_hash, payload.password.get_secret_value())
        return {"detail": "reauthenticated"}

    @app.post("/api/v3/auth/reauthenticate/oidc")
    def oidc_reauthentication(identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        if not context.identity_config or not identity.session or identity.auth_method != "oidc":
            raise AuthenticationError("需要 OIDC 实例管理员会话")
        context.identities.require_admin(identity.principal.subject, identity.session.token_hash)
        authorization, _ = context.identity_config.begin(actor=identity.principal.subject, session_hash=identity.session.token_hash, reauth=True)
        response = JSONResponse({"redirect_url": authorization.url})
        response.set_cookie(value=authorization.state, **login_state_cookie_kwargs())
        return response

    @app.post("/api/v3/auth/recovery/login")
    def recovery(payload: LocalLoginRequest, request: Request, response: Response, context: EnterpriseContext = Depends(get_context)):
        if not context.identities:
            raise AccessDeniedError("恢复登录未配置")
        service = context.identities
        env = service.env
        address = client_address(request, env)
        cidrs = [ipaddress.ip_network(item.strip()) for item in env.get("CDA_RECOVERY_ALLOWED_CIDRS", "127.0.0.1/32,::1/128").split(",") if item.strip()]
        if not address or not any(ipaddress.ip_address(address) in net for net in cidrs):
            raise AccessDeniedError("恢复登录来源不允许")
        require_origin(request, context.identity_config.base_url)
        service.limit("recovery:" + address, 5, 900)
        if not service.recovery_configured:
            raise AccessDeniedError("恢复登录配置不完整或不合法")
        expected = env.get("CDA_RECOVERY_PASSWORD_HASH", "")
        if not expected or not secrets.compare_digest(payload.username.encode("utf-8"), env.get("CDA_RECOVERY_USERNAME", "").encode("utf-8")) or not password_matches(payload.password.get_secret_value(), expected):
            raise AuthenticationError("恢复凭据不正确")
        cookie_session(response, service.issue(None, "recovery", issuer="recovery", recovery_address=address))
        return {"detail": "recovery_session_issued"}
