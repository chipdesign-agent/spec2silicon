"""在同一 canonical URL 显式协商 IDE DTO，保留原 Controller 和 JSON 契约。"""

from __future__ import annotations

from copy import deepcopy

from fastapi import APIRouter, FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.v3.ide_contract import IDE_MEDIA_TYPE, uses_ide_contract
from app.errors import NotAcceptableError


class IdeJSONResponse(JSONResponse):
    media_type = IDE_MEDIA_TYPE


def _dispatch(legacy: ASGIApp | None, modern: APIRoute, modern_app: ASGIApp) -> ASGIApp:
    async def handle(scope: Scope, receive: Receive, send: Send) -> None:
        if uses_ide_contract(Headers(scope=scope).get("accept")):
            scope["route"] = modern
            await modern_app(scope, receive, send)
        elif legacy is not None:
            await legacy(scope, receive, send)
        else:
            raise NotAcceptableError("此资源需要显式 Accept: " + IDE_MEDIA_TYPE)
    return handle


def install_ide_routes(app: FastAPI, router: APIRouter) -> None:
    """注册必须发生在旧路由之后、首次请求之前；不建立平行业务 URL。"""
    modern_routes: list[APIRoute] = []
    for route in router.routes:
        if not isinstance(route, APIRoute) or len(route.methods) != 1:
            raise ValueError("IDE 路由必须为单 HTTP 方法的 APIRoute")
        # 显式注册 APIRoute；新版 FastAPI 的 include_router 是延迟展开，不能假定已摊平。
        app.router.add_api_route(
            route.path, route.endpoint, response_model=route.response_model, status_code=route.status_code,
            tags=route.tags, dependencies=route.dependencies, summary=route.summary, description=route.description,
            response_description=route.response_description, responses=route.responses, methods=route.methods,
            operation_id=route.operation_id, response_class=route.response_class, name=route.name,
            response_model_include=route.response_model_include, response_model_exclude=route.response_model_exclude,
            response_model_by_alias=route.response_model_by_alias,
            response_model_exclude_unset=route.response_model_exclude_unset,
            response_model_exclude_defaults=route.response_model_exclude_defaults,
            response_model_exclude_none=route.response_model_exclude_none, openapi_extra=route.openapi_extra,
        )
        modern = app.router.routes.pop()
        if not isinstance(modern, APIRoute):
            raise ValueError("IDE 路由装配失败")
        legacy = next((item for item in app.routes if isinstance(item, APIRoute)
                       and item.path == modern.path and item.methods == modern.methods), None)
        if legacy is None:
            modern.app = _dispatch(None, modern, modern.app)
            app.router.routes.append(modern)
        else:
            legacy.app = _dispatch(legacy.app, modern, modern.app)
        modern_routes.append(modern)

    @app.middleware("http")
    async def contract_headers(request: Request, call_next):
        response = await call_next(request)
        if any(route.path_regex.fullmatch(request.url.path) for route in modern_routes):
            vary = [value.strip() for value in response.headers.get("Vary", "").split(",") if value.strip()]
            if not any(value.lower() in {"accept", "*"} for value in vary):
                vary.append("Accept")
            response.headers["Vary"] = ", ".join(vary)
            response.headers["Cache-Control"] = "no-store"
        return response

    previous_openapi = app.openapi
    app.openapi_schema = None

    def openapi() -> dict:
        schema = previous_openapi()
        if schema.get("x-chipdesign-ide-media-type") == IDE_MEDIA_TYPE:
            return schema
        modern = get_openapi(title=app.title, version=app.version, routes=modern_routes)
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for name, definition in modern.get("components", {}).get("schemas", {}).items():
            if name in components and components[name] != definition:
                raise ValueError(f"IDE 与旧 DTO 同名但定义不同：{name}")
            components[name] = definition
        for path, operations in modern["paths"].items():
            for method, operation in operations.items():
                target = schema["paths"][path][method]
                target["x-ide-contract"] = deepcopy(operation)
                body = operation.get("requestBody")
                if body and "application/json" in body["content"]:
                    target.setdefault("requestBody", {"required": True, "content": {}})["content"][IDE_MEDIA_TYPE] = (
                        deepcopy(body["content"]["application/json"])
                    )
                for status, response in operation.get("responses", {}).items():
                    content = response.get("content", {})
                    json_schema = content.get(IDE_MEDIA_TYPE, content.get("application/json"))
                    if json_schema is not None:
                        target.setdefault("responses", {}).setdefault(status, {"description": response["description"]})[
                            "content"
                        ] = {**target.get("responses", {}).get(status, {}).get("content", {}),
                             IDE_MEDIA_TYPE: deepcopy(json_schema)}
        schema["x-chipdesign-ide-media-type"] = IDE_MEDIA_TYPE
        return schema

    app.openapi = openapi
