"""Project 级 metadata 与活动：统一 IDE 协商路由；业务都在 AssetProjectStore。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from pydantic import ValidationError

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, require_csrf
from app.api.v3.designs import _authorize, _scope_id
from app.api.v3.ide_contract import DraftPrecondition, require_if_match, resource_etag
from app.api.v3.ide_routing import IdeJSONResponse, install_ide_routes
from app.design.asset_project import AssetProjectStore
from app.design.models import ProjectActivityList, ProjectMetadataPatch, ProjectMetadataView
from app.errors import InvalidRequestError
from app.persistence.platform_db import PlatformDatabase
from app.security.authorization import Action
from app.security.scope import ResourceScope

PROJECT_BASE = "/api/v3/projects/{tenant}/{project}"


def register_ide_project_routes(app: FastAPI, *, database: PlatformDatabase | None = None,
                               projects: AssetProjectStore | None = None) -> None:
    """挂载 Project metadata/活动路由；``projects`` 仅作为测试注入点。"""

    if projects is None:
        if database is None:
            raise InvalidRequestError("Project 路由缺少平台库配置")
        projects = AssetProjectStore(database)

    router = APIRouter(tags=["IDE Project"], default_response_class=IdeJSONResponse)

    def access(request: Request, identity: Identity, context: EnterpriseContext, action: Action,
               tenant: str, project: str) -> ResourceScope:
        scope = ResourceScope.project_scope(_scope_id(tenant), _scope_id(project))
        _authorize(identity, context, scope, action, "project", scope.project or "", request)
        return scope

    def project_etag(scope: ResourceScope, view: ProjectMetadataView) -> str:
        return resource_etag(resource=f"{scope.scope_key}/projects/{view.project_id}", precondition=DraftPrecondition(
            version=view.metadata_version, checksum=view.checksum,
        ))

    @router.get(PROJECT_BASE, response_model=ProjectMetadataView)
    def get_project(tenant: str, project: str, request: Request, response: Response,
                    identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.READ, tenant, project)
        view = projects.view(scope=scope)
        set_headers(response, etag=project_etag(scope, view))
        return view

    @router.patch(PROJECT_BASE, response_model=ProjectMetadataView)
    def patch_project(tenant: str, project: str, request: Request, response: Response,
                      payload: ProjectMetadataPatch, identity: Identity = Depends(require_csrf),
                      context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_PROJECT, tenant, project)
        current = projects.view(scope=scope)
        require_if_match(request.headers.get("if-match"), current_etag=project_etag(scope, current))
        saved = patch_store(projects, scope, payload, current, identity, request)
        set_headers(response, etag=project_etag(scope, saved))
        return saved

    @router.get(PROJECT_BASE + "/activities", response_model=ProjectActivityList)
    def project_activities(tenant: str, project: str, request: Request, response: Response,
                           limit: Annotated[int, Query(ge=1, le=100)] = 50,
                           identity: Identity = Depends(get_identity),
                           context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.READ, tenant, project)
        items = projects.activities(scope=scope, limit=limit)
        set_headers(response)
        return ProjectActivityList(items=items)

    def patch_store(projects: AssetProjectStore, scope: ResourceScope, payload: ProjectMetadataPatch,
                    current: ProjectMetadataView, identity: Identity, request: Request) -> ProjectMetadataView:
        try:
            return projects.patch(scope=scope, patch=payload, expected_version=current.metadata_version,
                                  expected_checksum=current.checksum, actor=identity.principal.subject,
                                  now=datetime.now(UTC))
        except ValidationError as exc:
            raise InvalidRequestError("Project PATCH 字段非法", detail=exc.errors()) from exc

    def set_headers(response: Response, *, etag: str | None = None) -> None:
        from app.api.v3.ide_contract import ide_response_headers

        headers = ide_response_headers(etag=etag)
        headers.pop("Content-Type", None)
        response.headers.update(headers)

    install_ide_routes(app, router)
