"""本地开发者登录路由：只挂在 ``local_token`` 模式，复用现有会话与 CSRF。"""

from __future__ import annotations

from urllib.parse import urlsplit
import re

from fastapi import Depends, FastAPI, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.api.v3.deps import EnterpriseContext, get_context
from app.api.v3.schemas import SimpleOk
from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.security.auth_mode import AuthMode, is_loopback_host
from app.security.identity import PrincipalKind
from app.security.session import csrf_cookie_kwargs, session_cookie_kwargs


class LocalLoginRequest(BaseModel):
    """浏览器表单请求；密码字段不进入日志或错误上下文。"""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(min_length=1, max_length=1024)

    @field_validator("username")
    @classmethod
    def _normalize_username(cls, value: str) -> str:
        candidate = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", candidate):
            raise ValueError("username must use 1..64 ASCII letters, digits, dots, underscores or hyphens")
        return candidate


def local_cookie_secure(request: Request, context: EnterpriseContext) -> bool:
    """仅回环 HTTP 开发实例关闭 Secure；其它部署始终保持 Secure。"""

    if context.settings.auth_mode is AuthMode.LOCAL_TOKEN and request.url.scheme == "http":
        return not is_loopback_host(request.url.hostname or "")
    return True


def _require_same_origin(request: Request) -> None:
    """浏览器跨站 POST 不得建立本地会话；无 Origin 的 CLI 请求仍可调用。"""

    raw = request.headers.get("origin")
    if not raw:
        return
    origin = urlsplit(raw)
    if origin.scheme not in {"http", "https"} or origin.netloc.lower() != request.url.netloc.lower():
        raise InvalidRequestError("登录请求来源与当前站点不匹配")


def register_local_login_routes(app: FastAPI) -> None:
    """注册本地登录端点；路由存在不代表当前模式已启用。"""

    @app.post("/api/v3/auth/local/login", response_model=SimpleOk)
    def local_login(
        payload: LocalLoginRequest,
        request: Request,
        response: Response,
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        if context.identities:
            from app.api.v3.auth import client_address, cookie_session, require_origin
            require_origin(request, context.identity_config.base_url)
            issued = context.identities.local_login(payload.username, payload.password.get_secret_value(),
                                                     client_address(request, context.identities.env))
            from app.security.access_settings import record_browser
            record_browser(context, issued.record.token_hash, request.headers.get("user-agent", ""))
            cookie_session(response, issued)
            return SimpleOk(detail="local_login_succeeded")
        if context.settings.auth_mode is not AuthMode.LOCAL_TOKEN:
            raise ConflictError("当前鉴权模式不使用本地开发者登录", mode=context.settings.auth_mode.value)
        account = context.local_account
        if account is None:
            raise ResourceNotFoundError("本地开发者登录未配置")
        _require_same_origin(request)
        account.authenticate(payload.username, payload.password.get_secret_value())
        principal = context.authz.principal(
            account.subject,
            kind=PrincipalKind.USER,
            issuer="local",
            display_name=account.username,
        )
        issued = context.sessions.issue(principal)
        secure = local_cookie_secure(request, context)
        response.set_cookie(
            value=issued.token,
            **session_cookie_kwargs(max_age=context.settings.session_ttl_s, secure=secure),
        )
        response.set_cookie(
            value=issued.csrf_token,
            **csrf_cookie_kwargs(max_age=context.settings.session_ttl_s, secure=secure),
        )
        return SimpleOk(detail="local_login_succeeded")


__all__ = ["LocalLoginRequest", "local_cookie_secure", "register_local_login_routes"]
