"""优化 Agent 的薄路由；会话读权与出站/执行授权分开。"""

from __future__ import annotations

import asyncio
import re

from fastapi import Depends, Header, Request
from fastapi.responses import StreamingResponse

from app.agent.llm_factory import selected_llm
from app.api.v3.deps import get_context, get_identity, require_csrf
from app.api.v3.designs import _workspace_scope
from app.api.v3.model_connections import freeze_model
from app.errors import AccessDeniedError, ConfigurationError, InvalidRequestError, ResourceNotFoundError
from app.persistence.physical_optimization_schema import PHYSICAL_OPTIMIZATION_MIGRATIONS
from app.persistence.schema import applied_migrations, table_names
from app.security.authorization import Action
from app.security.identity import PrincipalKind
from app.verification.physical_optimization_models import Approval, Id, MessageRequest, PlanEdit, SessionRequest
from app.verification.physical_optimization_service import PhysicalOptimizationService
from app.verification.physical_optimization_store import PhysicalOptimizationStore
from app.verification.physical_optimization_worker import install_optimization_worker


def register_physical_optimization(
    app, *, context, manager, runs, manifests, submissions=None, tasks=None, pins=None, service=None
) -> None:
    store = PhysicalOptimizationStore(context.database)

    def authorize(scope, session, *, execute: bool, rtl: bool = False):
        if context.models is None:
            raise ConfigurationError("企业模型服务未配置", reason="MODEL_NOT_CONFIGURED")
        principal = context.models.verify_actor(context, scope, session.model, Action.VIEW_EXECUTION)
        context.authz.authorize(principal, scope, Action.DOWNLOAD_ARTIFACT)
        if execute:
            context.authz.require_executable_workspace(principal, scope, Action.CREATE_RUN)
        if rtl:
            for action in (Action.EDIT_DESIGN, Action.COMMIT_DESIGN_REVISION):
                context.authz.authorize(principal, scope, action, require_workspace_member=True)
        return principal

    def model_for(scope, session):
        return selected_llm(
            context.models.bound(scope, session.model, lambda: authorize(scope, session, execute=False))
        ).client

    service = service or PhysicalOptimizationService(
        store=store,
        manager=manager,
        artifacts=context.artifacts,
        runs=runs,
        manifests=manifests,
        model_for=model_for,
        authorize=authorize,
        submissions=submissions,
        tasks=tasks,
        pins=pins,
    )
    app.state.physical_optimization = service
    path = "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/physical-optimizations"

    def scope_for(ctx, identity, tenant, project, workspace):
        scope = _workspace_scope(ctx, tenant, project, workspace)
        ctx.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION)
        # 新模块未迁移时返回真实未配置；不在注册或请求中隐式建表。
        with ctx.database.connection() as conn:
            markers = applied_migrations(conn)
            for migration in PHYSICAL_OPTIMIZATION_MIGRATIONS:
                if markers.get(migration.name) != migration.checksum:
                    raise ConfigurationError(
                        "物理优化会话迁移尚未应用或摘要不匹配", reason="OPTIMIZATION_SCHEMA_NOT_READY"
                    )
                for layout in migration.layouts:
                    if not layout.verify(conn):
                        raise ConfigurationError("物理优化表未就绪", reason="OPTIMIZATION_SCHEMA_NOT_READY")
        return scope

    def session_for(ctx, identity, tenant, project, workspace, design_id, sid, *, write=False):
        scope = scope_for(ctx, identity, tenant, project, workspace)
        session = service.store.get(scope, sid)
        if session.design_id != design_id:
            raise ResourceNotFoundError("当前设计不存在优化会话")
        if write and session.actor != identity.principal.subject:
            raise AccessDeniedError("只有会话发起人可以修改或批准优化计划")
        return scope, session

    def view(scope, session):
        model = session.model
        public = session.model_dump(mode="json") | {
            "model": {key: model.get(key) for key in ("source", "connection_id", "revision", "model")}
        }
        plan = service.store.plan(scope, session.session_id, session.version) if session.version else None
        return {
            "session": public,
            "plan": None if plan is None else plan.model_dump(mode="json") | {"checksum": plan.checksum},
            "trials": service.store.trials(scope, session.session_id),
            "messages": service.store.messages(scope, session.session_id),
        }

    @app.post(path, status_code=202)
    def create(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        payload: SessionRequest,
        request: Request,
        identity=Depends(require_csrf),
        ctx=Depends(get_context),
    ):
        scope = scope_for(ctx, identity, tenant, project, workspace)
        if identity.principal.kind != PrincipalKind.USER:
            raise AccessDeniedError("优化会话需要正式用户身份")
        key = request.headers.get("Idempotency-Key", "")
        if not re.fullmatch(r"[A-Za-z0-9._:-]{8,128}", key):
            raise InvalidRequestError("创建会话需要有效 Idempotency-Key")
        categories = ("design", "reports") if payload.include_rtl else ("reports",)
        frozen = freeze_model(request, ctx, identity, scope, categories=categories) | {
            "resource_scope": scope.model_dump(mode="json")
        }
        session = service.create(scope, design_id, identity.principal.subject, payload, frozen, key)
        return view(scope, session)

    @app.get(path)
    def listing(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        identity=Depends(get_identity),
        ctx=Depends(get_context),
    ):
        scope = scope_for(ctx, identity, tenant, project, workspace)
        return {
            "items": [
                {
                    "session_id": s.session_id,
                    "design_id": s.design_id,
                    "status": s.status,
                    "summary": s.summary,
                    "version": s.version,
                    "updated_at": s.updated_at,
                }
                for s in service.store.list(scope, design_id)
            ]
        }

    @app.get("/api/v3/workspaces/{tenant}/{project}/{workspace}/physical-optimization-activity")
    def activity(tenant: str, project: str, workspace: str, identity=Depends(get_identity), ctx=Depends(get_context)):
        scope = scope_for(ctx, identity, tenant, project, workspace)
        return {
            "items": [
                {"session_id": s.session_id, "design_id": s.design_id, "status": s.status, "summary": s.summary}
                for s in service.store.list(scope)
                if s.status not in {"COMPLETED", "CANCELED"}
            ]
        }

    @app.get(path + "/{sid}")
    def get(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        sid: Id,
        identity=Depends(get_identity),
        ctx=Depends(get_context),
    ):
        scope, session = session_for(ctx, identity, tenant, project, workspace, design_id, sid)
        return view(scope, session)

    @app.get(path + "/{sid}/evidence")
    def evidence(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        sid: Id,
        identity=Depends(get_identity),
        ctx=Depends(get_context),
    ):
        scope, session = session_for(ctx, identity, tenant, project, workspace, design_id, sid)
        ctx.authz.authorize(identity.principal, scope, Action.DOWNLOAD_ARTIFACT)
        return service.evidence(scope, session)

    @app.post(path + "/{sid}/messages", status_code=202)
    def message(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        sid: Id,
        payload: MessageRequest,
        identity=Depends(require_csrf),
        ctx=Depends(get_context),
    ):
        from app.agent.prompt_guard import assert_no_secrets

        scope, session = session_for(ctx, identity, tenant, project, workspace, design_id, sid, write=True)
        authorize(scope, session, execute=False)
        assert_no_secrets(payload.text, where="optimization message")
        return view(scope, service.store.message(scope, sid, payload.expected_version, payload.text))

    @app.patch(path + "/{sid}/plan")
    def edit(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        sid: Id,
        payload: PlanEdit,
        version: int = Header(alias="If-Match"),
        identity=Depends(require_csrf),
        ctx=Depends(get_context),
    ):
        scope, session = session_for(ctx, identity, tenant, project, workspace, design_id, sid, write=True)
        return view(scope, service.edit(scope, sid, version, payload))

    @app.post(path + "/{sid}/approve", status_code=202)
    def approve(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        sid: Id,
        payload: Approval,
        identity=Depends(require_csrf),
        ctx=Depends(get_context),
    ):
        scope, session = session_for(ctx, identity, tenant, project, workspace, design_id, sid, write=True)
        return view(scope, service.approve(scope, sid, payload, identity.principal.subject))

    @app.post(path + "/{sid}/resume", status_code=202)
    def resume(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        sid: Id,
        request: Request,
        identity=Depends(require_csrf),
        ctx=Depends(get_context),
    ):
        scope, session = session_for(ctx, identity, tenant, project, workspace, design_id, sid, write=True)
        categories = ("design", "reports") if session.request.include_rtl else ("reports",)
        frozen = freeze_model(request, ctx, identity, scope, categories=categories) | {
            "resource_scope": scope.model_dump(mode="json")
        }
        return view(scope, service.store.resume(scope, sid, frozen))

    @app.post(path + "/{sid}/cancel", status_code=202)
    def cancel(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        sid: Id,
        identity=Depends(require_csrf),
        ctx=Depends(get_context),
    ):
        scope, session = session_for(ctx, identity, tenant, project, workspace, design_id, sid, write=True)
        return view(scope, service.store.cancel(scope, sid))

    @app.get(path + "/{sid}/events")
    async def events(
        tenant: str,
        project: str,
        workspace: str,
        design_id: Id,
        sid: Id,
        request: Request,
        identity=Depends(get_identity),
        ctx=Depends(get_context),
    ):
        scope, session = session_for(ctx, identity, tenant, project, workspace, design_id, sid)
        raw = request.headers.get("Last-Event-ID", request.query_params.get("after", "0"))
        if not raw.isdigit() or int(raw) > session.event_seq:
            raise InvalidRequestError("事件游标无效")

        async def stream():
            after = int(raw)
            for _ in range(60):
                if await request.is_disconnected():
                    return
                current = get_identity(request, ctx)
                session_for(ctx, current, tenant, project, workspace, design_id, sid)
                for event in await asyncio.to_thread(service.store.events, scope, sid, after):
                    after = event.seq
                    yield f"id: {event.seq}\nevent: optimization\ndata: {event.model_dump_json()}\n\n"
                yield ": heartbeat\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        )

    with context.database.connection() as conn:
        ready_tables = table_names(conn)
    if all(
        layout.name in ready_tables for migration in PHYSICAL_OPTIMIZATION_MIGRATIONS for layout in migration.layouts
    ):
        install_optimization_worker(app, service)
