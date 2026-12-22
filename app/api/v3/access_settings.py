"""分层访问设置路由；认证、scope 门禁与业务服务分离。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Literal

from fastapi import Depends, FastAPI, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id, require_csrf
from app.api.v3.ide_contract import CursorBinding, CursorCodec, CursorPosition
from app.api.v3.schemas import LegacyMappingRequest, V3Model, _scope_id
from app.errors import AccessDeniedError, AuthenticationError, ConfigurationError, InvalidRequestError
from app.security.access_settings import (
    AccessQuery,
    ProjectSpaceService,
    SessionSettings,
    record_browser,
    require_user,
    token_subject,
)
from app.security.auth_mode import AuthMode
from app.security.authorization import Action, WorkspaceVisibility
from app.security.scope import ResourceScope, Role


class NamedToken(V3Model):
    name: str = Field(min_length=1, max_length=200)
    role: Literal["viewer", "developer"] = "developer"
    ttl_s: int = Field(default=90 * 86400, ge=300, le=90 * 86400)


class InitialMember(V3Model):
    username: str = Field(min_length=1, max_length=191)
    role: Literal["developer", "viewer", "auditor"]


class ProjectSpaceRequest(V3Model):
    members: list[InitialMember] = Field(default_factory=list, max_length=32)
    restrict_exports: bool = False
    tenant: str
    display_name: str = Field(min_length=1, max_length=200)
    visibility: WorkspaceVisibility = WorkspaceVisibility.PRIVATE
    project: str | None = None
    implementation_flow_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{0,63}$")

    @field_validator("tenant", "project")
    @classmethod
    def ids(cls, value: str | None) -> str | None:
        return _scope_id(value) if value is not None else None

    @field_validator("display_name")
    @classmethod
    def name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("名称不能为空")
        return value.strip()


class AuditFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(default="", max_length=200)
    subject: str = Field(default="", max_length=128)
    action: str = Field(default="", max_length=64)
    outcome: Literal["", "allowed", "denied"] = ""
    project: str = Field(default="", max_length=24)
    workspace: str = Field(default="", max_length=24)
    since: datetime | None = None
    until: datetime | None = None


def settings_position(
    context: EnterpriseContext, identity: Identity, resource: str, scope_key: str, limit: int, cursor: str
) -> CursorPosition | None:
    if not cursor:
        return None
    if context.settings.ide_cursor_key is None:
        raise ConfigurationError("续页需要配置游标签名密钥")
    binding = CursorBinding(
        scope_key=scope_key,
        subject=identity.principal.subject,
        resource=resource,
        filters={"limit": limit},
        sort="created_at,id:desc",
    )
    position = CursorCodec(context.settings.ide_cursor_key).decode(cursor, binding=binding)
    if position.created_at is None:
        raise InvalidRequestError("分页游标缺少时间坐标")
    return position


def register_access_settings_routes(app: FastAPI) -> None:
    @app.middleware("http")
    async def private_settings_response(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if (
            request.url.path.startswith(("/api/v3/access/", "/api/v3/auth/sessions", "/api/v3/project-spaces"))
            or "/service-tokens" in request.url.path
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    def scope_admin(
        context: EnterpriseContext, identity: Identity, tenant: str, project: str, workspace: str
    ) -> ResourceScope:
        from app.api.v3.app import _require_workspace_admin, _workspace_scope

        require_user(identity)
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.CREATE_RUN, target_type="service_token")
        _require_workspace_admin(identity.principal, scope)
        return scope

    def page(
        context: EnterpriseContext,
        identity: Identity,
        items: list[dict[str, Any]],
        resource: str,
        scope_key: str,
        filters: dict[str, Any],
        limit: int,
        cursor: str,
        total: int | None = None,
        watermark: str = "",
    ) -> dict[str, Any]:
        binding = CursorBinding(
            scope_key=scope_key,
            subject=identity.principal.subject,
            resource=resource,
            filters=filters | {"limit": limit},
            sort="created_at,id:desc",
        )
        codec = CursorCodec(context.settings.ide_cursor_key) if context.settings.ide_cursor_key else None
        if cursor:
            if codec is None:
                raise ConfigurationError("续页需要配置游标签名密钥")
            position = codec.decode(cursor, binding=binding)
            items = [
                row
                for row in items
                if (row["created_at"], row.get("id", row.get("session_id", row.get("token_id"))))
                < (position.created_at, position.id)
            ]
        available = len(items) > limit
        rows = items[:limit]
        next_cursor = None
        if available and codec and rows:
            row = rows[-1]
            identifier = row.get("id", row.get("session_id", row.get("token_id")))
            next_cursor = codec.encode(CursorPosition(id=identifier, created_at=row["created_at"]), binding=binding)
        return {
            "items": rows,
            "next_cursor": next_cursor,
            "has_more": next_cursor is not None,
            "count": len(rows),
            "total": total if total is not None else len(items),
            "complete": not available or codec is not None,
        }

    root = "/api/v3/workspaces/{tenant}/{project}/{workspace}/service-tokens"

    @app.get(root)
    def tokens(
        tenant: str,
        project: str,
        workspace: str,
        limit: int = Query(50, ge=1, le=100),
        cursor: str = Query("", max_length=4096),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> dict[str, Any]:
        scope = scope_admin(context, identity, tenant, project, workspace)
        position = settings_position(context, identity, "service_tokens", scope.scope_key, limit, cursor)
        items, total = AccessQuery(context.database).tokens(scope, limit=limit, position=position)
        return page(context, identity, items, "service_tokens", scope.scope_key, {}, limit, cursor, total=total)

    @app.post(root, status_code=201)
    def issue(
        tenant: str,
        project: str,
        workspace: str,
        payload: NamedToken,
        response: Response,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> dict[str, Any]:
        from app.settings.store import SettingsStore
        from app.settings.token_quota import resolve_token_limits

        if context.settings.auth_mode is AuthMode.NONE:
            raise AccessDeniedError("身份认证关闭时只能读取设置")
        scope = scope_admin(context, identity, tenant, project, workspace)
        limits = resolve_token_limits(SettingsStore(context.database), scope.tenant)
        issued = context.tokens.issue(
            subject=token_subject(payload.name),
            scope=scope,
            role=Role(payload.role),
            ttl_s=payload.ttl_s,
            issued_by=identity.principal.subject,
            name=payload.name.strip(),
            quota_per_user=limits.quota_per_user,
            recovery_minutes=limits.recovery_minutes,
        )
        response.headers["Cache-Control"] = "no-store"
        return {"token": issued.token, **issued.record.model_dump(mode="json")}

    @app.get("/api/v3/auth/sessions")
    def sessions(
        request: Request,
        limit: int = Query(50, ge=1, le=100),
        cursor: str = Query("", max_length=4096),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> dict[str, Any]:
        require_user(identity)
        if identity.session is None:
            raise ConfigurationError("此身份没有浏览器设备会话")
        if context.identities is None:
            record_browser(context, identity.session.token_hash, request.headers.get("user-agent", ""))
        service = SessionSettings(context)
        position = settings_position(context, identity, "sessions", "personal", limit, cursor)
        items = service.list(identity.principal.subject, identity.session.token_hash, limit=limit, position=position)
        return page(
            context,
            identity,
            items,
            "sessions",
            "personal",
            {},
            limit,
            cursor,
            total=service.count(identity.principal.subject),
        )

    @app.delete("/api/v3/auth/sessions/{session_id}")
    def revoke(
        session_id: str, identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)
    ) -> dict[str, Any]:
        require_user(identity)
        if not identity.session:
            raise AuthenticationError("需要浏览器会话")
        return {
            "revoked": SessionSettings(context).revoke(
                identity.principal.subject, identity.session.token_hash, session_id=session_id
            )
        }

    @app.post("/api/v3/auth/sessions/revoke-others")
    def revoke_others(
        identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)
    ) -> dict[str, Any]:
        require_user(identity)
        if not identity.session:
            raise AuthenticationError("需要浏览器会话")
        return {
            "revoked": SessionSettings(context).revoke(
                identity.principal.subject, identity.session.token_hash, others=True
            )
        }

    @app.get("/api/v3/access/audit/{domain}")
    def audit(
        domain: Literal["workspace", "authentication"],
        tenant: str = Query("", max_length=24),
        filters: AuditFilters = Depends(),
        limit: int = Query(50, ge=1, le=100),
        cursor: str = Query("", max_length=4096),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> dict[str, Any]:
        from app.api.v3.identity_admin import admin

        if domain == "authentication":
            admin(context, identity)
            scope_key = "instance"
        else:
            scope = ResourceScope.tenant_scope(_scope_id(tenant))
            context.authz.authorize(identity.principal, scope, Action.READ_AUDIT)
            scope_key = scope.scope_key
        query = filters.model_dump(mode="json")
        if (filters.since and filters.since.utcoffset() is None) or (
            filters.until and filters.until.utcoffset() is None
        ):
            raise InvalidRequestError("时间范围必须包含时区")
        if filters.since and filters.until and filters.since > filters.until:
            raise InvalidRequestError("开始时间必须早于结束时间")
        binding = CursorBinding(
            scope_key=scope_key,
            subject=identity.principal.subject,
            resource="audit:" + domain,
            filters=query | {"limit": limit},
            sort="created_at,id:desc",
        )
        codec = CursorCodec(context.settings.ide_cursor_key) if context.settings.ide_cursor_key else None
        position, watermark = None, None
        if cursor:
            if not codec:
                raise ConfigurationError("续页需要配置游标签名密钥")
            decoded = codec.decode(cursor, binding=binding)
            identifier, separator, watermark = decoded.id.partition(":")
            if not separator or not decoded.created_at:
                raise InvalidRequestError("审计游标格式非法")
            position = CursorPosition(id=identifier, created_at=decoded.created_at)
        items, total, watermark = AccessQuery(context.database).audit(domain, tenant, query, position, limit, watermark)
        more = len(items) > limit
        rows = items[:limit]
        next_cursor = (
            codec.encode(
                CursorPosition(id=rows[-1]["id"] + ":" + watermark, created_at=rows[-1]["created_at"]), binding=binding
            )
            if more and codec
            else None
        )
        return {
            "items": rows,
            "total": total,
            "count": len(rows),
            "next_cursor": next_cursor,
            "has_more": next_cursor is not None,
            "complete": not more or codec is not None,
        }

    @app.post("/api/v3/project-spaces", status_code=201)
    def create_project_space(
        payload: ProjectSpaceRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> dict[str, Any]:
        return ProjectSpaceService(context).create(
            identity, payload, request.headers.get("Idempotency-Key", ""), request_id(request)
        )

    @app.post("/api/v3/legacy-runs/validate")
    def validate_legacy(
        payload: LegacyMappingRequest,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> dict[str, Any]:
        from app.api.v3.app import _workspace_scope

        scope = _workspace_scope(context, payload.tenant, payload.project, payload.workspace)
        context.authz.authorize(
            identity.principal, scope, Action.MANAGE_ASSETS, target_type="legacy_run", target_id=payload.legacy_run_id
        )
        context.legacy.validate_run(scope, payload.legacy_run_id, context.artifacts.manifest)
        return {"verified": True, "detail": "Read-only history; submission verifies origin again."}
