"""企业 v3 Verification Task / Plan：薄控制器、授权与响应映射。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Depends, FastAPI, Query, Request, Response

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.config import IDE_CURSOR_KEY_ENV
from app.api.v3.designs import WORKSPACE_DESIGNS, _workspace_scope
from app.api.v3.ide_contract import CursorBinding, CursorCodec, CursorPosition
from app.api.v3.schemas import (
    VerificationPlanCreatedView,
    VerificationPlanCreateRequest,
    VerificationPlanListV3,
    VerificationPlanVersionView,
    VerificationTaskCreatedView,
    VerificationTaskCreateRequest,
    VerificationTaskListV3,
    VerificationTaskPageV3,
    VerificationTaskQueryV3,
    VerificationTaskUpdateRequest,
    VerificationTaskView,
)
from app.errors import ConfigurationError, InvalidRequestError
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.verification.task_service import VerificationTaskService
from app.workflow.unified.models import LogicalRun, StableId
from app.workflow.unified.runs import LogicalRunStore

WORKSPACE = "/api/v3/workspaces/{tenant}/{project}/{workspace}"
WORKSPACE_TASKS = f"{WORKSPACE}/tasks"
TASKS = f"{WORKSPACE_DESIGNS}/{{design_id}}/tasks"
TASK = f"{TASKS}/{{task_id}}"
WORKSPACE_TASK = f"{WORKSPACE}/tasks/{{task_id}}"
PLANS = f"{WORKSPACE_TASK}/plan-versions"
PLAN = f"{PLANS}/{{plan_version_id}}"
TASK_RUNS = f"{WORKSPACE_TASK}/runs"


def register_verification_task_routes(
    app: FastAPI, *, service: VerificationTaskService, runs: LogicalRunStore,
    cursor_key: bytes | None = None,
) -> None:
    """Task/Plan 与统一 Run 共享已装配的领域服务；本模块不执行 EDA。"""

    def authorize(
        identity: Identity,
        context: EnterpriseContext,
        scope: ResourceScope,
        action: Action,
        target_type: str,
        target_id: str,
        request: Request,
    ) -> None:
        context.authz.authorize(
            identity.principal,
            scope,
            action,
            target_type=target_type,
            target_id=target_id,
            request_id=request_id(request),
            require_workspace_member=action is Action.MANAGE_VERIFICATION_TASK,
        )

    def task_for_scope(scope: ResourceScope, task_id: str):
        return service.get_for_scope(scope=scope, task_id=task_id)

    @app.get(WORKSPACE_TASKS, response_model=VerificationTaskPageV3)
    def list_workspace_tasks(
        tenant: str,
        project: str,
        workspace: str,
        request: Request,
        design_id: StableId | None = None,
        include_archived: bool = False,
        limit: int = Query(default=50, ge=1, le=100),
        cursor: str | None = Query(default=None, min_length=1, max_length=4096),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> VerificationTaskPageV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(
            identity.principal, scope, Action.VIEW_DESIGN, request_id=request_id(request),
        )
        if design_id is not None:
            authorize(identity, context, scope, Action.VIEW_DESIGN, "design", design_id, request)

        query = VerificationTaskQueryV3(
            design_id=design_id, include_archived=include_archived, limit=limit,
        )
        position = None
        signer = None
        if cursor_key is None:
            if cursor is not None:
                raise ConfigurationError(
                    "Verification Task pagination requires the signed cursor key", env=IDE_CURSOR_KEY_ENV,
                )
        else:
            signer = CursorCodec(cursor_key)
            binding = CursorBinding(
                scope_key=scope.scope_key,
                subject=identity.principal.subject,
                resource=f"{scope.scope_key}/verification-tasks",
                filters=query.model_dump(mode="json"),
                sort="updated_at:desc",
            )
            position = signer.decode(cursor, binding=binding) if cursor is not None else None

        items, total, has_more = service.list_workspace(
            scope=scope,
            limit=limit,
            include_archived=include_archived,
            design_id=design_id,
            after_updated_at=position.created_at if position is not None else None,
            after_task_id=position.id if position is not None else None,
        )
        next_cursor = None
        if signer is not None and has_more and items:
            last = items[-1].task
            next_cursor = signer.encode(
                CursorPosition(id=last.task_id, created_at=last.updated_at), binding=binding,
            )
        return VerificationTaskPageV3(
            items=[VerificationTaskView.from_summary(item) for item in items],
            total=total,
            next_cursor=next_cursor,
            has_more=next_cursor is not None,
            complete=not has_more,
            filters=query,
        )

    @app.get(TASKS, response_model=VerificationTaskListV3)
    def list_tasks(
        tenant: str,
        project: str,
        workspace: str,
        design_id: StableId,
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        include_archived: bool = False,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> VerificationTaskListV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        authorize(identity, context, scope, Action.VIEW_DESIGN, "design", design_id, request)
        items = service.list(
            scope=scope,
            design_id=design_id,
            limit=limit,
            include_archived=include_archived,
        )
        return VerificationTaskListV3(
            items=[VerificationTaskView.from_summary(item) for item in items],
            total=len(items),
        )

    @app.post(TASKS, response_model=VerificationTaskCreatedView, status_code=201)
    def create_task(
        tenant: str,
        project: str,
        workspace: str,
        design_id: StableId,
        payload: VerificationTaskCreateRequest,
        request: Request,
        response: Response,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> VerificationTaskCreatedView:
        scope = _workspace_scope(context, tenant, project, workspace)
        authorize(
            identity, context, scope, Action.MANAGE_VERIFICATION_TASK, "design", design_id, request
        )
        task, initial_plan = service.create(
            scope=scope,
            design_id=design_id,
            task_key=payload.task_key,
            name=payload.name,
            description=payload.description,
            actor=identity.principal.subject,
            now=datetime.now(UTC),
            initial_plan=payload.initial_plan,
            initial_message=payload.initial_message,
        )
        summary = service.summary(scope=scope, design_id=design_id, task_id=task.task_id)
        response.headers["ETag"] = _etag(summary.task.version)
        return VerificationTaskCreatedView(
            task=VerificationTaskView.from_summary(summary),
            initial_plan=(
                None if initial_plan is None else VerificationPlanVersionView.from_record(initial_plan)
            ),
        )

    @app.get(TASK, response_model=VerificationTaskView)
    def get_task(
        tenant: str,
        project: str,
        workspace: str,
        design_id: StableId,
        task_id: StableId,
        request: Request,
        response: Response,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> VerificationTaskView:
        scope = _workspace_scope(context, tenant, project, workspace)
        authorize(identity, context, scope, Action.VIEW_DESIGN, "design", design_id, request)
        summary = service.summary(scope=scope, design_id=design_id, task_id=task_id)
        response.headers["ETag"] = _etag(summary.task.version)
        return VerificationTaskView.from_summary(summary)

    @app.patch(TASK, response_model=VerificationTaskView)
    def update_task(
        tenant: str,
        project: str,
        workspace: str,
        design_id: StableId,
        task_id: StableId,
        payload: VerificationTaskUpdateRequest,
        request: Request,
        response: Response,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> VerificationTaskView:
        scope = _workspace_scope(context, tenant, project, workspace)
        authorize(
            identity, context, scope, Action.MANAGE_VERIFICATION_TASK, "verification_task", task_id, request
        )
        expected = _if_match(request.headers.get("if-match"))
        service.update(
            scope=scope,
            design_id=design_id,
            task_id=task_id,
            expected_version=expected,
            name=payload.name,
            description=payload.description,
            status=payload.status,
            actor=identity.principal.subject,
            now=datetime.now(UTC),
        )
        summary = service.summary(scope=scope, design_id=design_id, task_id=task_id)
        response.headers["ETag"] = _etag(summary.task.version)
        return VerificationTaskView.from_summary(summary)

    @app.get(PLANS, response_model=VerificationPlanListV3)
    def list_plans(
        tenant: str,
        project: str,
        workspace: str,
        task_id: StableId,
        request: Request,
        limit: int = Query(default=100, ge=1, le=200),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> VerificationPlanListV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        authorize(
            identity, context, scope, Action.VIEW_DESIGN, "verification_task", task_id, request
        )
        task = task_for_scope(scope, task_id)
        items = service.list_plans(scope=scope, design_id=task.design_id, task_id=task_id, limit=limit)
        return VerificationPlanListV3(
            items=[VerificationPlanVersionView.from_record(item) for item in items],
            total=len(items),
        )

    @app.post(PLANS, response_model=VerificationPlanCreatedView)
    def append_plan(
        tenant: str,
        project: str,
        workspace: str,
        task_id: StableId,
        payload: VerificationPlanCreateRequest,
        request: Request,
        response: Response,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> VerificationPlanCreatedView:
        scope = _workspace_scope(context, tenant, project, workspace)
        authorize(
            identity, context, scope, Action.MANAGE_VERIFICATION_TASK, "verification_task", task_id, request
        )
        task = task_for_scope(scope, task_id)
        plan, created = service.append_plan(
            scope=scope,
            design_id=task.design_id,
            task_id=task_id,
            body=payload.body(),
            message=payload.message,
            actor=identity.principal.subject,
            now=datetime.now(UTC),
        )
        response.status_code = 201 if created else 200
        return VerificationPlanCreatedView(
            plan=VerificationPlanVersionView.from_record(plan), created=created
        )

    @app.get(PLAN, response_model=VerificationPlanVersionView)
    def get_plan(
        tenant: str,
        project: str,
        workspace: str,
        task_id: StableId,
        plan_version_id: StableId,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> VerificationPlanVersionView:
        scope = _workspace_scope(context, tenant, project, workspace)
        authorize(
            identity, context, scope, Action.VIEW_DESIGN, "verification_task", task_id, request
        )
        task = task_for_scope(scope, task_id)
        plan = service.get_plan(
            scope=scope,
            design_id=task.design_id,
            task_id=task_id,
            plan_version_id=plan_version_id,
        )
        return VerificationPlanVersionView.from_record(plan)

    @app.get(TASK_RUNS)
    def list_task_runs(
        tenant: str,
        project: str,
        workspace: str,
        task_id: StableId,
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> tuple[LogicalRun, ...]:
        scope = _workspace_scope(context, tenant, project, workspace)
        authorize(
            identity, context, scope, Action.VIEW_EXECUTION, "verification_task", task_id, request
        )
        task = task_for_scope(scope, task_id)
        return runs.list_for_task(
            scope=scope, design_id=task.design_id, task_id=task_id, limit=limit
        )


def _if_match(header: str | None) -> int:
    raw = (header or "").strip()
    if raw.startswith("W/"):
        raw = raw[2:].strip()
    raw = raw.strip('"')
    if not raw.isdigit():
        raise InvalidRequestError("修改 Verification Task 必须带 If-Match: <version>", header=header)
    return int(raw)


def _etag(version: int) -> str:
    return f'"{version}"'


__all__ = ["register_verification_task_routes"]
