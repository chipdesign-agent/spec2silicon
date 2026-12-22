"""Routes and lifecycle for opt-in paired ORFS strategy experiments."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, Request

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id, require_csrf
from app.api.v3.designs import _workspace_scope
from app.api.v3.model_connections import web_selection
from app.errors import ChipDesignError, ConflictError, InvalidRequestError, ResourceNotFoundError
from app.observability.logging import get_logger
from app.persistence.orfs_experiment_store import OrfsExperimentStore
from app.security.authorization import Action
from app.security.execution_authorization import ExecutionAuthorizationGate, experiment_delegation
from app.security.identity import PrincipalKind
from app.tools.eda.orfs_experiments import ExperimentRequest, OrfsExperiment, OrfsPolicy, PromotionDecision, RunId
from app.tools.eda.orfs_manager import OrfsRunManager
from app.verification.orfs_experiment_service import OrfsExperimentService
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.runs import LogicalRunStore

logger = get_logger("orfs.experiments")


def register_orfs_experiments(app: FastAPI, *, context: EnterpriseContext, manager: OrfsRunManager,
                              runs: LogicalRunStore, manifests: RunManifestStore) -> None:
    store = OrfsExperimentStore(context.database)
    gate = ExecutionAuthorizationGate(context.database, mode=context.settings.auth_mode)
    service = OrfsExperimentService(store, manager, context.artifacts, runs, manifests)
    path = "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/physical-experiments"

    def policy_view(policy: OrfsPolicy) -> dict:
        return {**policy.model_dump(), "policy_id": policy.policy_id}

    def view(plan: OrfsExperiment, decision: PromotionDecision | None, *, submitted: bool = False) -> dict:
        trials = []
        for trial in plan.trials():
            run = None if submitted else manager.get_run(scope=plan.scope, run_id=trial.run_id)
            trials.append({**trial.model_dump(), "status": run.status if run else None})
        return {
            "plan": {
                **plan.model_dump(),
                "control_policy": policy_view(plan.control_policy),
                "challenger_policy": policy_view(plan.challenger_policy),
            },
            "trials": trials,
            "decision": decision,
            "default_policy": policy_view(plan.control_policy if submitted else store.champion(plan.scope, plan.cohort_digest)),
        }

    @app.post(path, status_code=202)
    def create(tenant: str, project: str, workspace: str, design_id: str,
               payload: ExperimentRequest, request: Request,
               identity: Identity = Depends(require_csrf),
               ctx: EnterpriseContext = Depends(get_context)):
        scope = _workspace_scope(ctx, tenant, project, workspace)
        if identity.principal.kind != PrincipalKind.USER:
            raise InvalidRequestError("常驻配对实验需要工作区用户身份")
        for action in (Action.CREATE_RUN, Action.DOWNLOAD_ARTIFACT):
            ctx.authz.require_executable_workspace(
                identity.principal, scope, action, target_type="orfs_experiment",
                target_id=design_id, request_id=request_id(request),
            )
        selection = web_selection(request, ctx, identity, scope, Action.CREATE_RUN,
                                  categories=("reports",), executable=True)
        plan = service.start(scope, design_id, identity.principal.subject, payload, selection)
        return view(plan, None, submitted=True)

    @app.get(path)
    def recent(tenant: str, project: str, workspace: str, design_id: str, request: Request,
               identity: Identity = Depends(get_identity), ctx: EnterpriseContext = Depends(get_context)):
        scope = _workspace_scope(ctx, tenant, project, workspace)
        ctx.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        return {"items": store.recent_for_design(scope, design_id)}

    @app.get(path + "/{experiment_id}")
    def get(tenant: str, project: str, workspace: str, design_id: str, experiment_id: RunId,
            request: Request, identity: Identity = Depends(get_identity),
            ctx: EnterpriseContext = Depends(get_context)):
        scope = _workspace_scope(ctx, tenant, project, workspace)
        ctx.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        plan, decision = store.get(scope, experiment_id)
        if plan.design_id != design_id:
            raise ResourceNotFoundError("当前设计没有该配对试验")
        return view(plan, decision)

    def tick() -> None:
        for plan in store.active():
            try:
                gate.check_orfs(experiment_delegation(plan.actor, plan.scope),
                                plan.scope, plan.experiment_id, plan.actor)
                service.advance(plan)
            except ConflictError:
                # The ORFS manager can be at capacity. The durable plan will be retried.
                continue
            except ChipDesignError as exc:
                store.finish(plan, PromotionDecision(
                    outcome="blocked", reason=f"experiment_{exc.code}",
                ))

    previous = app.router.lifespan_context

    async def poll() -> None:
        while True:
            try:
                await asyncio.to_thread(tick)
            except Exception:  # noqa: BLE001 - retry the durable queue after transient infrastructure failures
                logger.warning("orfs experiment poll failed")
            await asyncio.sleep(5)

    @asynccontextmanager
    async def lifespan(current: FastAPI):
        async with previous(current) as state:
            task = asyncio.create_task(poll())
            try:
                yield state
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app.router.lifespan_context = lifespan
