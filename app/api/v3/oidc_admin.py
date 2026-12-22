"""OIDC 身份提供方管理路由：连接测试与配置投影。

边界：

* 读写走已有设置中心（``identity.oidc_*`` 键），本模块只补连接测试；
* 测试只做 discovery + JWKS 可达性校验，不执行真实登录，不伪造认证成功；
* 所有响应只含脱敏投影，client_secret 永远不出现明文；
* 鉴权关闭时测试端点返回 403，不依赖前端隐藏按钮。
"""

from __future__ import annotations

import os
import time
from collections.abc import Mapping

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.errors import AuthenticationError, ConfigurationError, ConflictError
from app.observability.logging import get_logger
from app.security.authorization import Action
from app.security.oidc import (
    MemoryLoginAttemptStore,
    OidcClient,
    OidcDiscovery,
    OidcSettings,
)
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope
from app.settings.store import SettingsStore

logger = get_logger("api.v3.oidc_admin")

TEST_TIMEOUT_S = 10.0


class OidcConnectionTestResult(BaseModel):
    """连接测试结论：只报告可达性，不伪造认证成功。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    state: str = Field(pattern=r"^(passed|failed|running)$")
    issuer: str = ""
    authorization_endpoint: str = ""
    token_endpoint: str = ""
    jwks_uri: str = ""
    detail: str = ""
    elapsed_ms: int = 0


class OidcConfigView(BaseModel):
    """OIDC 配置投影：敏感项只有末四位。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant: str
    configured: bool
    issuer: str = ""
    client_id: str = ""
    client_secret_hint: str = ""
    redirect_uri: str = ""
    scopes: str = ""
    groups_claim: str = ""
    token_auth_method: str = ""
    source: str = "none"


def register_oidc_admin_routes(
    app: FastAPI,
    *,
    env: Mapping[str, str] | None = None,
    settings_store: SettingsStore | None = None,
) -> None:
    """挂载 OIDC 管理路由；``settings_store`` 仅作为测试注入点。"""

    source = os.environ if env is None else env

    def _resolve_store() -> SettingsStore | None:
        return settings_store

    @app.get(
        "/api/v3/settings/{tenant}/identity/oidc",
        response_model=OidcConfigView,
    )
    def get_oidc_config(
        tenant: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> OidcConfigView:
        tenant_id = _tenant(tenant)
        _authorize_admin(context, identity, tenant_id, request)
        store = _resolve_store()
        if store is None:
            return OidcConfigView(tenant=tenant_id, configured=False, source="none")
        issuer = store.read(tenant_id, "identity.oidc_issuer") or ""
        client_id = store.read(tenant_id, "identity.oidc_client_id") or ""
        secret_hint = ""
        secret_record = store.get(tenant_id, "identity.oidc_client_secret")
        if secret_record is not None:
            secret_hint = secret_record.hint
        redirect_uri = store.read(tenant_id, "identity.oidc_redirect_uri") or ""
        scopes = store.read(tenant_id, "identity.oidc_scopes") or ""
        groups_claim = store.read(tenant_id, "identity.oidc_groups_claim") or ""
        auth_method = store.read(tenant_id, "identity.oidc_token_auth_method") or ""
        configured = bool(issuer and client_id and redirect_uri)
        oid_entry = bool(issuer or client_id or secret_record is not None)
        env_has = bool(
            (source.get("CDA_OIDC_ISSUER") or "").strip()
            or (source.get("CDA_OIDC_CLIENT_ID") or "").strip()
        )
        if configured:
            result_source = "database"
        elif oid_entry:
            result_source = "database_partial"
        elif env_has:
            result_source = "environment"
        else:
            result_source = "none"
        return OidcConfigView(
            tenant=tenant_id,
            configured=configured,
            issuer=str(issuer),
            client_id=str(client_id),
            client_secret_hint=secret_hint,
            redirect_uri=str(redirect_uri),
            scopes=str(scopes),
            groups_claim=str(groups_claim),
            token_auth_method=str(auth_method),
            source=result_source,
        )

    @app.post(
        "/api/v3/settings/{tenant}/identity/oidc/test",
        response_model=OidcConnectionTestResult,
    )
    def test_oidc_connection(
        tenant: str,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> OidcConnectionTestResult:
        tenant_id = _tenant(tenant)
        _authorize_admin(context, identity, tenant_id, request)
        store = _resolve_store()
        started = time.monotonic()
        try:
            if store is None:
                settings = OidcSettings.from_env(source)
            else:
                settings = OidcSettings.from_store(store, tenant_id, env=source)
        except ConfigurationError as exc:
            return OidcConnectionTestResult(
                state="failed",
                detail=f"配置不完整：{exc.message}",
                elapsed_ms=_elapsed(started),
            )
        client = OidcClient(settings, attempts=MemoryLoginAttemptStore())
        try:
            discovery: OidcDiscovery = client.discovery()
        except AuthenticationError as exc:
            return OidcConnectionTestResult(
                state="failed",
                issuer=settings.issuer,
                detail=f"discovery 失败：{exc.message}",
                elapsed_ms=_elapsed(started),
            )
        try:
            client._http.get_json(discovery.jwks_uri, timeout=TEST_TIMEOUT_S)
        except AuthenticationError as exc:
            return OidcConnectionTestResult(
                state="failed",
                issuer=discovery.issuer,
                authorization_endpoint=discovery.authorization_endpoint,
                token_endpoint=discovery.token_endpoint,
                jwks_uri=discovery.jwks_uri,
                detail=f"JWKS 不可达：{exc.message}",
                elapsed_ms=_elapsed(started),
            )
        return OidcConnectionTestResult(
            state="passed",
            issuer=discovery.issuer,
            authorization_endpoint=discovery.authorization_endpoint,
            token_endpoint=discovery.token_endpoint,
            jwks_uri=discovery.jwks_uri,
            detail="discovery 与 JWKS 可达；未执行真实登录",
            elapsed_ms=_elapsed(started),
        )


def _tenant(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not SCOPE_ID_PATTERN.match(candidate):
        from app.errors import InvalidRequestError

        raise InvalidRequestError("租户 ID 非法", value=value)
    return candidate


def _authorize_admin(
    context: EnterpriseContext,
    identity: Identity,
    tenant: str,
    request: Request,
) -> None:
    if context.identities is not None:
        raise ConflictError("OIDC 管理已迁移到 /api/v3/settings/identity；不再按租户管理")
    context.authz.authorize(
        identity.principal,
        ResourceScope.tenant_scope(tenant),
        Action.MANAGE_SETTINGS,
        target_type="oidc_config",
        target_id=tenant,
        request_id=request_id(request),
    )


def _elapsed(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


__all__ = [
    "OidcConfigView",
    "OidcConnectionTestResult",
    "register_oidc_admin_routes",
]
