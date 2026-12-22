"""Workspace-scoped scheduler resource accounting for task overview."""
from fastapi import Depends, FastAPI, Request

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.api.v3.designs import _authorize, _workspace_scope
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.task_resources import TaskResourceService, TaskResourceStatus
from app.scheduling.compute import ComputeView, compute_views
from app.security.authorization import Action


def register_task_resource_routes(app: FastAPI, database: PlatformDatabase) -> None:
    service = TaskResourceService(database)

    @app.get("/api/v3/workspaces/{tenant}/{project}/{workspace}/compute-environments", response_model=list[ComputeView])
    def get_compute_environments(tenant: str, project: str, workspace: str, request: Request,
                                 identity: Identity = Depends(get_identity),
                                 context: EnterpriseContext = Depends(get_context)) -> list[ComputeView]:
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.VIEW_EXECUTION, "workspace", scope.scope_key, request)
        return compute_views(scope)

    @app.get("/api/v3/workspaces/{tenant}/{project}/{workspace}/task-resources", response_model=TaskResourceStatus)
    def get_task_resources(tenant: str, project: str, workspace: str, request: Request,
                           identity: Identity = Depends(get_identity),
                           context: EnterpriseContext = Depends(get_context)) -> TaskResourceStatus:
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.VIEW_EXECUTION, "workspace", scope.scope_key, request)
        return service.status(scope)
