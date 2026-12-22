"""统一 Run 的 Debug 建账/续跑/取消入口；控制器不调用模型或判定 EDA。"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id, require_csrf
from app.api.v3.designs import _workspace_scope
from app.api.v3.unified_patches import RUN
from app.errors import AuthenticationError, ResourceNotFoundError
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.verification.debug_models import DebugExecution
from app.verification.debug_service import DebugService
from app.verification.debug_worker import DebugWorker
from app.workflow.unified.models import Contract, LogicalRun, Name, StableId
from app.workflow.unified.runs import LogicalRunStore


class DebugStartRequest(Contract):
    stage_id: Name


def install_debug_worker(
    app: FastAPI, *, service: DebugService, authorize: Callable[[ResourceScope, str, str], None],
) -> None:
    """随应用生命周期消费持久队列；启动装配不触发模型解析或调用。"""
    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(current: FastAPI):
        async with previous(current) as state:
            worker = DebugWorker(service, authorize=authorize)
            current.state.debug_worker = worker
            worker.start()
            try:
                yield state
            finally:
                await asyncio.to_thread(worker.close)

    app.router.lifespan_context = lifespan


def register_unified_debug_routes(app: FastAPI, *, runs: LogicalRunStore, service: DebugService) -> None:
    def visible_scope(
        tenant: str, project: str, workspace: str, request: Request,
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        return scope

    def current_run(run_id: StableId, scope: ResourceScope = Depends(visible_scope)) -> LogicalRun:
        run = runs.get(scope=scope, run_id=run_id)
        if run is None:
            raise ResourceNotFoundError("逻辑 Run 不存在")
        return run

    def writable_run(
        request: Request, run: LogicalRun = Depends(current_run), identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> LogicalRun:
        context.authz.require_executable_workspace(
            identity.principal, run.scope, Action.REVIEW_PATCH,
            target_type="debug_execution", target_id=run.run_id, request_id=request_id(request),
        )
        return run

    @app.post(f"{RUN}/debug", status_code=202)
    def start_debug(payload: DebugStartRequest, request: Request, run: LogicalRun = Depends(writable_run),
                    identity: Identity = Depends(require_csrf),
                    context: EnterpriseContext = Depends(get_context)) -> DebugExecution:
        # 202 只确认持久建账；是否开始/结束以账本为准，后台 Worker 或显式 resume 消费。
        context.authz.authorize(identity.principal, run.scope, Action.DOWNLOAD_ARTIFACT,
                                target_type="debug_evidence", target_id=run.run_id, request_id=request_id(request))
        if service.delegated is True:
            from app.api.v3.model_connections import freeze_model
            delegation = freeze_model(request, context, identity, run.scope, categories=("design", "reports"))
            return service.start(scope=run.scope, run_id=run.run_id, stage_id=payload.stage_id,
                                 actor=identity.principal.subject, delegation=delegation)
        return service.start(scope=run.scope, run_id=run.run_id, stage_id=payload.stage_id,
                             actor=identity.principal.subject)

    @app.post(f"{RUN}/debug/resume")
    def resume_debug(request: Request, run: LogicalRun = Depends(writable_run),
                     identity: Identity = Depends(require_csrf),
                     context: EnterpriseContext = Depends(get_context)) -> DebugExecution:
        def authorize(current: DebugExecution) -> None:
            # 显式续跑也逐节点重验；服务令牌沿原请求认证，不能提升为同名目录主体。
            refreshed = get_identity(request, context)
            if ((refreshed.principal.subject, refreshed.principal.kind)
                    != (identity.principal.subject, identity.principal.kind)):
                raise AuthenticationError("Debug 续跑身份已变化")
            context.authz.require_executable_workspace(
                refreshed.principal, run.scope, Action.REVIEW_PATCH,
                target_type="debug_execution", target_id=run.run_id, request_id=request_id(request),
            )
            context.authz.authorize(refreshed.principal, run.scope, Action.DOWNLOAD_ARTIFACT,
                                    target_type="debug_evidence", target_id=run.run_id, request_id=request_id(request))

        return service.execute(scope=run.scope, run_id=run.run_id, authorize=authorize)

    @app.post(f"{RUN}/debug/cancel")
    def cancel_debug(run: LogicalRun = Depends(writable_run)) -> DebugExecution:
        return service.cancel(scope=run.scope, run_id=run.run_id)

    @app.get(f"{RUN}/debug")
    def debug_state(run: LogicalRun = Depends(current_run)) -> DebugExecution:
        return service.get(scope=run.scope, run_id=run.run_id)

    @app.get(f"{RUN}/debug/trace")
    def debug_trace(request: Request, run: LogicalRun = Depends(current_run),
                    identity: Identity = Depends(get_identity),
                    context: EnterpriseContext = Depends(get_context)) -> dict:
        context.authz.authorize(identity.principal, run.scope, Action.DOWNLOAD_ARTIFACT,
                                target_type="debug_trace", target_id=run.run_id, request_id=request_id(request))
        return service.trace(scope=run.scope, run_id=run.run_id)
