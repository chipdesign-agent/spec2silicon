"""Workspace design collaboration endpoints."""
from fastapi import Depends, FastAPI, Request
from starlette.datastructures import Headers

from app.api.v3.deps import get_context, get_identity, request_id, require_csrf
from app.api.v3.designs import _workspace_scope
from app.design.collaboration import Collaboration, Command, checkout_header
from app.security.authorization import Action


class CheckoutHeader:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        token = checkout_header.set(Headers(scope=scope).get("x-cda-checkout", ""))
        try:
            await self.app(scope, receive, send)
        finally:
            checkout_header.reset(token)


def register_collaboration(app: FastAPI) -> None:
    app.add_middleware(CheckoutHeader)
    path = "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/collaboration"

    def invoke(request, identity, context, command=None):
        params = request.path_params
        scope = _workspace_scope(context, params["tenant"], params["project"], params["workspace"])
        context.authz.authorize(identity.principal, scope, Action.VIEW_DESIGN)
        if command and command.op in {"open", "submit"}:
            context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION)
        service = Collaboration(context.database, getattr(app.state, "orfs_run_manager", None))
        return service.apply(scope, params["design_id"], identity.principal, command, request_id(request))

    @app.get(path)
    def read(tenant: str, project: str, workspace: str, design_id: str, request: Request,
             identity=Depends(get_identity), context=Depends(get_context)):
        return invoke(request, identity, context)

    @app.post(path)
    def change(tenant: str, project: str, workspace: str, design_id: str, request: Request, command: Command,
               identity=Depends(require_csrf), context=Depends(get_context)):
        return invoke(request, identity, context, command)
