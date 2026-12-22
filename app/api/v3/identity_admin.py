"""实例身份管理 API；所有写动作要求 Cookie CSRF 与实例管理员。"""

from __future__ import annotations

import hashlib
import secrets
from typing import Literal

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, require_csrf
from app.errors import AuthenticationError, ChipDesignError, InvalidRequestError, ConflictError, ResourceNotFoundError
from app.security.identity_models import IdentityUser, OidcDraft
from app.security.session import SESSION_COOKIE, hash_session_token

PREFIX = "/api/v3/settings/identity"
TEST_COOKIE = "cda_oidc_test"


class Mutation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    version: str = ""
    local_enabled: bool | None = None


class CreateUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(min_length=12, max_length=1024)
    instance_admin: bool = False


class RecoveryPassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(min_length=12, max_length=1024)


class EnabledRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class ChangeUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    instance_admin: bool | None = None
    display_name: str | None = Field(default=None, max_length=256)
    password: SecretStr | None = Field(default=None, min_length=12, max_length=1024)


def key(request: Request) -> str:
    value = request.headers.get("idempotency-key", "")
    if not value or len(value) > 128:
        raise InvalidRequestError("需要 1..128 字符的 Idempotency-Key")
    return value


def admin(context, identity, *, recent=False, recovery=False):
    if not context.identities or not identity.session:
        raise AuthenticationError("需要企业实例管理员会话")
    from app.security.instance_authorization import InstanceAction, InstanceAuthorizationService
    InstanceAuthorizationService(context.identities).authorize(identity.principal.subject, identity.session.token_hash,
                                                              InstanceAction.RECOVER if recovery else InstanceAction.MANAGE_IDENTITY,
                                                              recent=recent)
    return identity.principal.subject, identity.session.token_hash


def register_identity_routes(app: FastAPI) -> None:
    @app.get(PREFIX + "/config")
    def config(identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        admin(context, identity, recovery=True)
        policy = context.identities.policy()
        return {"policy": policy.model_dump(mode="json"), "active": context.identity_config.version(policy.active_version).public() if policy.active_version else None,
                "draft": context.identity_config.version(policy.draft_version).public() if policy.draft_version else None,
                "redirect_uri": context.identity_config.base_url + "/api/v3/auth/callback",
                "test_redirect_uri": context.identity_config.base_url + "/api/v3/auth/oidc-test/callback",
                "recovery_configured": context.identities.recovery_configured,
                "auth_mode": context.settings.auth_mode.value}

    @app.post(PREFIX + "/oidc/versions")
    def save(payload: OidcDraft, request: Request, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        actor, _ = admin(context, identity)
        expected = request.headers.get("if-match", "").strip('"')
        if not expected.isdigit():
            raise InvalidRequestError("需要 If-Match 策略版本")
        return context.identity_config.save(actor, payload, int(expected)).public()

    @app.get(PREFIX + "/oidc/versions")
    def versions(after: str = "", identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        admin(context, identity)
        from app.security.identity_models import OidcVersion
        with context.identities.repository.transaction() as tx:
            return {"items": [OidcVersion.model_validate(row).public() for row in tx.rows("versions", after=after, limit=100)]}

    @app.post(PREFIX + "/oidc/versions/{version}/connection-tests")
    def connection_test(version: str, request: Request, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        actor, session_hash = admin(context, identity)
        context.identities.limit("oidc-test:" + actor, 5, 300)
        result = context.identity_config.connection_test(actor, session_hash, version, key(request))
        return {k: v for k, v in result.items() if k != "session_hash"}

    @app.post(PREFIX + "/oidc/versions/{version}/login-tests")
    def login_test(version: str, request: Request, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        actor, session_hash = admin(context, identity)
        context.identities.limit("oidc-test:" + actor, 5, 300)
        from datetime import timedelta
        context.identity_config.version(version)
        operation_id = secrets.token_hex(32)
        # 授权 state 不通过 JSON 暴露；测试窗口从受保护站内入口获取跳转与独立 Cookie。
        with context.identities.repository.transaction() as tx:
            tx.put("operations", operation_id, {"operation_id": operation_id, "kind": "login", "version": version,
                                               "actor": actor, "session_hash": session_hash, "state": "pending_launch",
                                               "expires_at": (context.identities.now() + timedelta(minutes=30)).isoformat()}, new=True)
        return {"operation_id": operation_id, "launch_url": PREFIX + "/operations/" + operation_id + "/launch"}

    @app.get(PREFIX + "/operations/{operation}/launch")
    def launch(operation: str, identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        actor, session_hash = admin(context, identity)
        with context.identities.repository.transaction() as tx:
            result = tx.get("operations", operation, lock=True)
            if not result or result.get("actor") != actor or result.get("session_hash") != session_hash or result.get("state") != "pending_launch":
                raise AuthenticationError("登录测试不属于当前会话或已完成")
            tx.put("operations", operation, result | {"state": "launching"})
        authorization, _ = context.identity_config.begin(actor=actor, session_hash=session_hash, version_id=result["version"], operation_id=operation)
        response = RedirectResponse(authorization.url, status_code=302)
        response.set_cookie(TEST_COOKIE, authorization.state, secure=True, httponly=True, samesite="lax", path="/api/v3", max_age=600)
        return response

    @app.get(PREFIX + "/operations/{operation}")
    def operation(operation: str, identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        actor, session_hash = admin(context, identity)
        with context.identities.repository.transaction() as tx:
            result = tx.get("operations", operation)
        if not result or result.get("actor") != actor or result.get("session_hash") != session_hash:
            raise AuthenticationError("测试结果不属于当前会话")
        return {k: v for k, v in result.items() if k not in {"session_hash", "authorization_url", "state_cookie"}}

    @app.get("/api/v3/auth/oidc-test/callback")
    def test_callback(request: Request, state: str = Query(default="", max_length=512), code: str = Query(default="", max_length=4096),
                      error: str = Query(default="", max_length=256), context: EnterpriseContext = Depends(get_context)):
        cookie = request.cookies.get(TEST_COOKIE, "")
        if not state or not cookie or not secrets.compare_digest(state.encode("utf-8"), cookie.encode("utf-8")):
            raise AuthenticationError("测试 state Cookie 不匹配")
        with context.identities.repository.transaction() as tx:
            attempt = tx.get("attempts", "sha256:" + hashlib.sha256(state.encode()).hexdigest())
        if not attempt or attempt["metadata"].get("session_hash") != hash_session_token(request.cookies.get(SESSION_COOKIE, "")):
            raise AuthenticationError("测试发起会话不匹配")
        operation_id = attempt["metadata"].get("operation_id") or hashlib.sha256(state.encode()).hexdigest()
        try:
            context.identity_config.complete(state, code, test=True, session_hash=hash_session_token(request.cookies.get(SESSION_COOKIE, "")), error=bool(error))
        except ChipDesignError:
            with context.identities.repository.transaction() as tx:
                result = tx.get("operations", operation_id)
                if result and result.get("state") != "passed":
                    tx.put("operations", operation_id, result | {"state": "failed", "detail": "Login verification failed"})
        response = RedirectResponse("/settings/identity?operation=" + operation_id, status_code=303)
        response.delete_cookie(TEST_COOKIE, path="/api/v3", secure=True, httponly=True, samesite="lax")
        return response

    @app.post(PREFIX + "/oidc/{action}")
    def transition(action: Literal["activate", "disable", "rollback"], payload: Mutation, request: Request,
                   identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        actor, session_hash = admin(context, identity, recent=True, recovery=action != "activate")
        if request.headers.get("if-match", "").strip('"') != str(payload.expected_revision):
            raise InvalidRequestError("If-Match 与请求策略版本不一致")
        return context.identity_config.transition(actor, session_hash, action, payload.expected_revision, version=payload.version, key=key(request))

    @app.patch(PREFIX + "/policy")
    def policy(payload: Mutation, request: Request, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        actor, session_hash = admin(context, identity, recent=True, recovery=payload.local_enabled is True)
        if request.headers.get("if-match", "").strip('"') != str(payload.expected_revision):
            raise InvalidRequestError("If-Match 与请求策略版本不一致")
        return context.identity_config.transition(actor, session_hash, "policy", payload.expected_revision, local_enabled=payload.local_enabled, key=key(request))

    @app.get(PREFIX + "/users")
    def users(after: str = "", limit: int = Query(default=100, ge=1, le=100), identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        admin(context, identity)
        with context.identities.repository.transaction() as tx:
            rows = tx.rows("users", after=after, limit=limit)
        return {"items": [IdentityUser.model_validate(row).public() for row in rows], "next": rows[-1]["subject"] if len(rows) == limit else None}

    @app.post(PREFIX + "/users")
    def create_user(payload: CreateUser, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        actor, _ = admin(context, identity, recent=True)
        return context.identities.create_user(actor, payload.username, payload.password.get_secret_value(), admin=payload.instance_admin).public()

    @app.patch(PREFIX + "/users/{subject}")
    def update_user(subject: str, payload: ChangeUser, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        actor, _ = admin(context, identity, recent=True)
        return context.identities.update_user(actor, subject, enabled=payload.enabled, admin=payload.instance_admin,
                                             display_name=payload.display_name, password=payload.password.get_secret_value() if payload.password else None).public()

    @app.delete(PREFIX + "/users/{subject}/sessions")
    def revoke_sessions(subject: str, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        actor, _ = admin(context, identity, recent=True)
        context.identities.sessions.revoke_all(subject)
        with context.identities.repository.transaction() as tx:
            context.identities.audit(tx, "sessions_revoked", actor, target=subject)
        return {"detail": "sessions_revoked"}

    @app.get(PREFIX + "/users/{subject}/sessions")
    def user_sessions(subject: str, identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        admin(context, identity)
        from app.security.access_settings import SessionSettings
        return {"items": SessionSettings(context).list(subject)}

    @app.post(PREFIX + "/recovery/users/{subject}")
    def recover_user(subject: str, payload: RecoveryPassword, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        admin(context, identity, recent=True, recovery=True)
        return context.identities.recover_user(subject, payload.password.get_secret_value()).public()

    @app.get(PREFIX + "/tokens")
    def tokens(after: str = "", identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        admin(context, identity)
        with context.database.connection() as conn:
            rows = context.database.fetch_all(conn, "SELECT token_id FROM platform_service_tokens WHERE token_id>%s ORDER BY token_id LIMIT 100", (after,))
        items = []
        for row in rows:
            found = context.tokens.get_with_scope(row["token_id"])
            if found:
                record, scope = found
                with context.identities.repository.transaction() as tx:
                    metadata = tx.get("tokens", record.token_id) or {"issued_by": "legacy_unknown", "enabled": True, "last_used_at": None}
                items.append({"token_id": record.token_id, "subject": record.subject, "scope_key": scope.scope_key,
                              "role": record.role, "expires_at": record.expires_at, "revoked_at": record.revoked_at,
                              "issued_by": metadata["issued_by"], "enabled": metadata["enabled"], "last_used_at": metadata["last_used_at"]})
        return {"items": items, "next": rows[-1]["token_id"] if len(rows) == 100 else None}

    @app.patch(PREFIX + "/tokens/{token_id}")
    def token_status(token_id: str, payload: EnabledRequest, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        actor, _ = admin(context, identity, recent=True)
        with context.identities.repository.transaction() as tx:
            context.identities.policy(tx, lock=True)
            context.identities.assert_actor(tx, actor)
            found = context.tokens.get_with_scope(token_id, connection=tx.connection)
            if not found:
                raise ResourceNotFoundError("服务令牌不存在")
            record, scope = found
            if payload.enabled and record.revoked_at is not None:
                raise ConflictError("已撤销的服务令牌不能重新启用")
            metadata = tx.get("tokens", token_id, lock=True) or {"token_id": token_id, "subject": record.subject, "kind": "token", "issued_by": "legacy_unknown", "last_used_at": None, "scope": scope.model_dump(mode="json")}
            metadata["enabled"] = payload.enabled
            tx.put("tokens", token_id, metadata)
            context.identities.audit(tx, "service_token_status", actor, target=token_id)
        return {"detail": "service_token_status_changed"}

    @app.get(PREFIX + "/events")
    def events(after: str = "", identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        admin(context, identity)
        with context.identities.repository.transaction() as tx:
            return {"items": tx.rows("events", after=after, limit=100)}
