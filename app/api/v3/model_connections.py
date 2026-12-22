"""个人连接 API 和工作区模型选择；HTTP 不承载其他人的 owner 或第三方密钥覆盖。"""
from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from app.agent.llm_factory import LLMSelection, selected_llm
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, require_csrf
from app.api.v3.settings import _require_member
from app.errors import AccessDeniedError, AuthenticationError, ChipDesignError, InvalidRequestError, LLMUnavailableError
from app.security.auth_mode import AuthMode
from app.security.authorization import Action
from app.security.identity import PrincipalKind
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope
from app.settings.connections import ConnectionWrite
from app.settings.model_execution import ModelSelection

CID = Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]
Revision = Annotated[int, Header(alias="If-Match", ge=1)]


class DefaultWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_id: str | None = Field(pattern=r"^[a-f0-9]{32}$")
    revision: int | None = Field(default=None, ge=1)


class TestWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["connection", "generation"]


def _owner(tenant: str, identity: Identity, context: EnterpriseContext) -> str:
    if (context.settings.auth_mode not in {AuthMode.LOCAL, AuthMode.OIDC} or identity.session is None
            or identity.principal.kind is not PrincipalKind.USER or identity.restricted):
        raise AuthenticationError("个人模型设置需要正式用户会话")
    if not SCOPE_ID_PATTERN.fullmatch(tenant):
        raise InvalidRequestError("租户 ID 非法")
    _require_member(identity.principal, tenant)
    return identity.principal.subject


def requested_model(request: Request) -> ModelSelection:
    values = request.headers.getlist("X-CDA-Model-Selection")
    if not values:
        return ModelSelection()
    if len(values) != 1 or len(values[0]) > 512:
        raise InvalidRequestError("模型选择格式非法")
    try:
        return ModelSelection.model_validate_json(values[0])
    except ValueError:
        raise InvalidRequestError("模型选择格式非法") from None


def freeze_model(request: Request, context: EnterpriseContext, identity: Identity, scope: ResourceScope,
                 *, categories: tuple[str, ...] = ("design",)) -> dict:
    if context.models is None:
        raise LLMUnavailableError("企业模型服务未配置", reason="MODEL_NOT_CONFIGURED")
    subjects = request.headers.getlist("X-CDA-Model-Subject")
    if subjects and subjects != [identity.principal.subject]:
        raise AccessDeniedError("工作区模型选择属于不同会话，请刷新页面")
    selection = requested_model(request)
    if context.settings.auth_mode not in {AuthMode.LOCAL, AuthMode.OIDC} or identity.restricted:
        raise AccessDeniedError("开发或受限身份不能使用企业模型")
    if identity.principal.kind is PrincipalKind.USER and identity.session is None:
        raise AuthenticationError("模型调用需要正式用户会话")
    return context.models.freeze(scope, identity.principal, selection, frozenset(categories), credential_id=identity.credential_id)


def web_selection(request: Request, context: EnterpriseContext, identity: Identity, scope: ResourceScope, action: Action,
                  *, categories: tuple[str, ...] = ("design",), executable: bool = False) -> LLMSelection:
    if "reports" in categories:
        context.authz.authorize(identity.principal, scope, Action.DOWNLOAD_ARTIFACT)
    frozen = freeze_model(request, context, identity, scope, categories=categories)

    def authorize():
        current = get_identity(request, context)
        if current.restricted or current.credential_id != identity.credential_id:
            raise AccessDeniedError("当前身份已变更或受限")
        if executable:
            context.authz.require_executable_workspace(current.principal, scope, action)
        else:
            context.authz.authorize(current.principal, scope, action)
        if "reports" in categories:
            context.authz.authorize(current.principal, scope, Action.DOWNLOAD_ARTIFACT)
        return current.principal

    model = context.models.bound(scope, frozen, authorize)
    request.state.selected_model = model
    return selected_llm(model)


def model_receipt(request: Request) -> str | None:
    model = getattr(request.state, "selected_model", None)
    if model is None or not model.used:
        return None
    return json.dumps({**model.source, "mode": "live"}, separators=(",", ":"), ensure_ascii=True)


def register_model_connection_routes(app: FastAPI) -> None:
    base = "/api/v3/settings/{tenant}/model-connections"

    @app.get(base)
    def list_connections(tenant: str, identity: Identity = Depends(get_identity), ctx: EnterpriseContext = Depends(get_context)):
        subject = _owner(tenant, identity, ctx)
        enabled = ctx.models.personal_enabled
        return {"tenant": tenant, "subject": subject, "enabled": enabled,
                "items": ctx.models.personal.list(tenant, subject) if enabled else [],
                "targets": [t.public() for t in ctx.models.catalog.targets.values()] if enabled else []}

    @app.post(base, status_code=201)
    def create(tenant: str, payload: ConnectionWrite, identity: Identity = Depends(require_csrf), ctx: EnterpriseContext = Depends(get_context)):
        subject = _owner(tenant, identity, ctx)
        ctx.models.require_enabled()
        return ctx.models.personal.save(tenant, subject, payload)

    @app.get(base + "/{connection_id}")
    def get(tenant: str, connection_id: CID, identity: Identity = Depends(get_identity), ctx: EnterpriseContext = Depends(get_context)):
        subject = _owner(tenant, identity, ctx)
        ctx.models.require_enabled()
        return ctx.models.personal.get(tenant, subject, connection_id)

    @app.patch(base + "/{connection_id}")
    def update(tenant: str, connection_id: CID, payload: ConnectionWrite, revision: Revision,
               identity: Identity = Depends(require_csrf), ctx: EnterpriseContext = Depends(get_context)):
        subject = _owner(tenant, identity, ctx)
        ctx.models.require_enabled()
        return ctx.models.personal.save(tenant, subject, payload, connection_id=connection_id, expected_revision=revision)

    @app.delete(base + "/{connection_id}")
    def delete(tenant: str, connection_id: CID, revision: Revision, identity: Identity = Depends(require_csrf),
               ctx: EnterpriseContext = Depends(get_context)):
        subject = _owner(tenant, identity, ctx)
        ctx.models.require_enabled()
        ctx.models.personal.delete(tenant, subject, connection_id, revision)
        return {"detail": "revoked"}

    @app.put(base + "/default")
    def default(tenant: str, payload: DefaultWrite, identity: Identity = Depends(require_csrf),
                ctx: EnterpriseContext = Depends(get_context)):
        subject = _owner(tenant, identity, ctx)
        ctx.models.require_enabled()
        return ctx.models.personal.set_default(tenant, subject, payload.connection_id, expected_revision=payload.revision)

    def run_probe(request: Request, ctx: EnterpriseContext, identity: Identity, tenant: str,
                  connection_id: str, revision: int, kind: str) -> dict:
        owner = _owner(tenant, identity, ctx)

        def authorize() -> None:
            if _owner(tenant, get_identity(request, ctx), ctx) != owner:
                raise AccessDeniedError("个人模型测试会话已改变")

        return ctx.models.probe(tenant, owner, connection_id, revision, kind=kind, authorize=authorize)

    @app.post(base + "/{connection_id}/models")
    def discovery(tenant: str, connection_id: CID, revision: Revision, request: Request,
                  identity: Identity = Depends(require_csrf), ctx: EnterpriseContext = Depends(get_context)):
        return run_probe(request, ctx, identity, tenant, connection_id, revision, "models")

    @app.post(base + "/{connection_id}/tests")
    def test(tenant: str, connection_id: CID, payload: TestWrite, revision: Revision, request: Request,
             identity: Identity = Depends(require_csrf), ctx: EnterpriseContext = Depends(get_context)):
        return run_probe(request, ctx, identity, tenant, connection_id, revision, payload.kind)

    @app.get("/api/v3/workspaces/{tenant}/{project}/{workspace}/model-options")
    def options(tenant: str, project: str, workspace: str, identity: Identity = Depends(get_identity),
                ctx: EnterpriseContext = Depends(get_context)):
        from app.api.v3.designs import _workspace_scope
        scope = _workspace_scope(ctx, tenant, project, workspace)
        ctx.authz.authorize(identity.principal, scope, Action.VIEW_DESIGN)
        if (ctx.settings.auth_mode not in {AuthMode.LOCAL, AuthMode.OIDC} or identity.restricted
                or not ctx.models.live or (identity.principal.kind is PrincipalKind.USER and not identity.session)):
            return {"personal": [], "organization": []}
        policy = ctx.models.catalog.projects.get(f"{scope.tenant}/{scope.project}")
        if not policy:
            return {"personal": [], "organization": []}
        personal = []
        if ctx.models.personal_enabled and identity.principal.kind is PrincipalKind.USER and identity.session:
            personal = [row for row in ctx.models.personal.list(scope.tenant, identity.principal.subject)
                        if row["verified"] and row["target_id"] in policy.personal_targets]
        organization = []
        if ctx.models.catalog.targets and (identity.principal.kind is PrincipalKind.USER or (
                identity.principal.kind is PrincipalKind.SERVICE and identity.principal.subject in policy.service_subjects)):
            for pid in sorted(policy.organization_providers):
                try:
                    value = ctx.models.organization.resolve_snapshot(scope.tenant, pid, decrypt=False)
                except ChipDesignError:
                    continue
                if value:
                    record, _, target = value
                    organization.append({"connection_id": record.provider_id, "display_name": record.display_name or record.provider_id,
                                         "model": record.model, "protocol": target.protocol})
        return {"personal": personal, "organization": organization}
