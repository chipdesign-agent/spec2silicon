"""项目生命周期管理；只读取当前凭据的管理范围。"""
from typing import Any, Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, require_csrf
from app.api.v3.designs import _authorize, _scope_id
from app.persistence.project_retention import change_state, inventory
from app.security.authorization import Action
from app.security.scope import ResourceScope


class Transition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    target: Literal['active', 'archived', 'trash']
    revision: int = Field(ge=0, strict=True)


def register_retention_routes(app: FastAPI) -> None:
    @app.get('/api/v3/resources/projects')
    def resources(request: Request, identity: Identity = Depends(get_identity),
                  context: EnterpriseContext = Depends(get_context)) -> list[dict[str, Any]]:
        items = {}
        for binding in identity.principal.bindings:
            scope = binding.scope
            if scope.workspace or binding.role.value != ('project_admin' if scope.project else 'tenant_admin'):
                continue
            _authorize(identity, context, scope, Action.EDIT_PROJECT if scope.project else Action.MANAGE_QUOTAS,
                       'project_inventory', scope.scope_key, request)
            for row in inventory(context.database, scope):
                items[row['tenant_id'], row['project_id']] = row
        return list(items.values())

    @app.post('/api/v3/resources/projects/{tenant}/{project}')
    def transition(tenant: str, project: str, payload: Transition, request: Request,
                   identity: Identity = Depends(require_csrf),
                   context: EnterpriseContext = Depends(get_context)) -> dict[str, bool]:
        scope = ResourceScope.project_scope(_scope_id(tenant), _scope_id(project))
        _authorize(identity, context, scope, Action.EDIT_PROJECT, 'project_' + payload.target, project, request)
        change_state(context.database, scope, identity.principal.subject, payload.target, payload.revision)
        return {'ok': True}
