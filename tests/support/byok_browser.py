"""独立回环浏览器验收。真实 Local 登录、BYOK 路由和测试库；不装配生产服务。"""
from __future__ import annotations

import json
import os
import secrets
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socket import AF_INET, SOCK_STREAM, socket
from threading import Thread, Timer
from types import SimpleNamespace
from uuid import uuid4

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.v3.auth import register_auth_routes
from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import CONTEXT_ATTR, EnterpriseContext, get_identity
from app.api.v3.local_auth import register_local_login_routes
from app.api.v3.model_connections import register_model_connection_routes
from app.errors import ChipDesignError, ResourceNotFoundError
from app.persistence.identity_directory import MemoryIdentityRepository
from app.persistence.platform_db import PlatformDatabase
from app.persistence.space_store import SpaceView
from app.security.auth_mode import AuthMode
from app.security.authorization import AuthorizationService, WorkspaceVisibility
from app.security.identity import RoleBinding
from app.security.identity_models import AuthPolicy, IdentityUser, username_key
from app.security.identity_service import IdentityService
from app.security.password_codec import password_hash
from app.security.scope import ResourceScope, Role
from app.security.session import MemorySessionStore, SessionService
from app.settings.connections import ConnectionWrite, ModelConnectionStore
from app.settings.crypto import SecretBox
from app.settings.model_execution import ModelExecutionService
from app.settings.model_policy import ModelCatalog, ModelTarget, ProjectModelPolicy
from app.settings.providers import ProviderStore
from tests.support.mysql_env import load_test_env, settings_from_test_env


class FixtureModel(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def send_json(self, value: dict) -> None:
        body = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions" or not self.headers.get("Authorization", "").startswith("Bearer "):
            self.send_error(401)
            return
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if data["model"] != "fixture-model":
            self.send_error(404)
            return
        self.send_json({"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]})


def make_app(db: PlatformDatabase, tenant: str, model_port: int, origin: str, dist: Path) -> FastAPI:
    repo = MemoryIdentityRepository()
    sessions = SessionService(MemorySessionStore())
    users = {name: f"user:fixture-{name}" for name in ("alice", "bob")}
    with repo.transaction() as tx:
        tx.put("policy", "instance", AuthPolicy().model_dump(mode="json"), new=True)
        for name, subject in users.items():
            user = IdentityUser(subject=subject, username=name, username_key=username_key(name),
                                display_name=name, password_hash=SecretStr(password_hash("Fixture-BYOK-only-292!")))
            tx.put("users", subject, user.stored(), lookup=user.username_key, new=True)
    workspace = ResourceScope.workspace_scope(tenant, "chip", "main", users["alice"])
    space = SpaceView(tenant=tenant, tenant_name="BYOK Fixture", project="chip", project_name="Chip",
                      workspace="main", workspace_name="Main", owner=users["alice"],
                      role=Role.DEVELOPER, visibility=WorkspaceVisibility.SHARED)

    def resolve_workspace(tenant_id, project, workspace_id):
        if (tenant_id, project, workspace_id) != (tenant, "chip", "main"):
            raise ResourceNotFoundError("夹具工作区不存在")
        return workspace

    directory = SimpleNamespace(
        bindings_for=lambda subject: (RoleBinding(scope=ResourceScope.tenant_scope(tenant), role=Role.DEVELOPER),)
        if subject in users.values() else (),
        workspace_visibility=lambda scope: WorkspaceVisibility.SHARED if scope == workspace else None,
        scope_exists=lambda scope: scope.tenant == tenant,
        record_audit=lambda _: None,
    )
    spaces = SimpleNamespace(list_spaces=lambda subject: [space] if subject in users.values() else [],
                             resolve_workspace=resolve_workspace)
    authz = AuthorizationService(directory)
    identities = IdentityService(repo, authz, sessions)
    target = ModelTarget(target_id="browser-target", protocol="openai", base_url=f"http://127.0.0.1:{model_port}/v1",
                         models=("fixture-model",), discover_models=False)
    policy = ProjectModelPolicy(personal_targets={"browser-target"}, organization_providers={"browser-company"}, data_categories={"design"})
    catalog = ModelCatalog([target], {f"{tenant}/chip": policy}, test_loopback=True)
    box = SecretBox(secrets.token_bytes(32))
    personal = ModelConnectionStore(db, box, catalog)
    organization = ProviderStore(db, box=box, catalog=catalog)
    model = organization.put(tenant, "browser-company", target_id="browser-target", base_url=None,
                             model="fixture-model", api_key=secrets.token_urlsafe(24), display_name="Fixture company")
    organization.mark_verified(model)
    personal.save(tenant, users["bob"], ConnectionWrite(display_name="Bob private model", target_id="browser-target",
        model="fixture-model", key_action="replace", api_key=SecretStr(secrets.token_urlsafe(24))))
    models = ModelExecutionService(personal, organization, personal_enabled=True,
                                   limits=SimpleNamespace(acquire=lambda *_: nullcontext()))
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    setattr(app.state, CONTEXT_ATTR, EnterpriseContext(settings=EnterpriseSettings(auth_mode=AuthMode.LOCAL),
        database=db, directory=directory, spaces=spaces, sessions=sessions, authz=authz, tokens=None,
        artifacts=None, legacy=None, oidc=None, local_tokens=None, identities=identities,
        identity_config=SimpleNamespace(base_url=origin), models=models))
    register_auth_routes(app)
    register_local_login_routes(app)
    register_model_connection_routes(app)

    @app.exception_handler(ChipDesignError)
    async def safe_error(request, error):
        if "/model-connections" in request.url.path:
            print(f"BYOK fixture request: {request.method} HTTP {error.http_status} {error.code}", flush=True)
        return JSONResponse(error.public_dict(), status_code=error.http_status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        fields = [{"loc": list(item["loc"]), "type": item["type"]} for item in error.errors()]
        if "/model-connections" in request.url.path:
            print(f"BYOK fixture validation: {request.method} {fields}", flush=True)
        return JSONResponse({"code": "INVALID_REQUEST", "context": {"errors": fields}}, status_code=422)

    @app.get("/api/v3/health")
    def health():
        return {"version": "0.3.0", "auth": "local", "local_login_available": True, "oidc_configured": False}

    @app.get(f"/api/v3/workspaces/{tenant}/chip/main/overview")
    def overview(_identity=Depends(get_identity)):
        return {"designs": 0, "revisions": 0, "runs": 0, "active_runs": 0, "confirmed_passed": 0,
                "confirmed_failed": 0, "in_progress": [], "recent_failures": [], "recent_results": []}

    @app.get(f"/api/v3/workspaces/{tenant}/chip/main/designs")
    def designs(_identity=Depends(get_identity)):
        return {"items": [], "next_cursor": None}

    app.mount("/assets", StaticFiles(directory=dist / "assets"))

    @app.get("/{path:path}")
    def index(path: str, _request: Request):
        if path.startswith("api/"):
            raise ResourceNotFoundError("夹具未装配此路由")
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})

    return app


def main() -> None:
    if os.environ.get("CDA_BYOK_IT_LOCAL_STORAGE") != "1":
        raise SystemExit("只允许显式启用本机 BYOK 测试存储")
    settings = settings_from_test_env(load_test_env()).platform
    if settings.host not in {"127.0.0.1", "localhost", "::1"} or settings.port != 3306 or settings.database != "cda_test":
        raise SystemExit("拒绝连接非本机 cda_test")
    db = PlatformDatabase(settings)
    tenant = f"byok-ui-{uuid4().hex[:12]}"
    dist = Path(__file__).resolve().parents[2] / "web" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("需要先完成前端构建")
    with db.transaction() as conn:
        db.execute(conn, "INSERT INTO platform_tenants (tenant_id, display_name, created_at) VALUES (%s,%s,UTC_TIMESTAMP(6))", (tenant, tenant))
    try:
        with ThreadingHTTPServer(("127.0.0.1", 0), FixtureModel) as provider, socket(AF_INET, SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            origin = f"http://localhost:{port}"
            thread = Thread(target=provider.serve_forever, daemon=True)
            thread.start()
            timer = None
            try:
                app = make_app(db, tenant, provider.server_port, origin, dist)
                with TestClient(app, base_url=origin.replace("http://", "https://")) as probe:
                    response = probe.post("/api/v3/auth/local/login", json={"username": "alice", "password": "Fixture-BYOK-only-292!"})
                    assert response.status_code == 200, response.status_code
                    result = probe.get(f"/api/v3/settings/{tenant}/model-connections")
                    assert result.status_code == 200, result.status_code
                    assert result.json()["subject"] == "user:fixture-alice" and result.json()["items"] == []
                    session = probe.get("/api/v3/auth/session").json()
                    csrf = {"X-CSRF-Token": session["csrf_token"]}
                    base = f"/api/v3/settings/{tenant}/model-connections"
                    created = probe.post(base, headers=csrf, json={"display_name": "Startup probe", "target_id": "browser-target",
                        "model": "fixture-model", "enabled": True, "key_action": "replace", "api_key": secrets.token_urlsafe(24)})
                    assert created.status_code == 201, created.status_code
                    cid = created.json()["connection_id"]
                    csrf["If-Match"] = "1"
                    tested = probe.post(f"{base}/{cid}/tests", headers=csrf, json={"kind": "generation"})
                    assert tested.status_code == 200, tested.status_code
                    options = probe.get(f"/api/v3/workspaces/{tenant}/chip/main/model-options")
                    assert options.status_code == 200 and options.json()["organization"], options.status_code
                    assert probe.delete(f"{base}/{cid}", headers=csrf).status_code == 200
                server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False))
                timer = Timer(540, lambda: setattr(server, "should_exit", True))
                timer.daemon = True
                timer.start()
                print(f"Browser fixture workspace: {origin}/workspaces/{tenant}/chip/main/overview", flush=True)
                server.run(sockets=[listener])
            finally:
                if timer is not None:
                    timer.cancel()
                provider.shutdown()
                thread.join()
    finally:
        with db.transaction() as conn:
            for table in ("platform_model_connection_defaults", "platform_model_connections", "platform_model_organization",
                          "platform_llm_providers", "platform_tenants"):
                db.execute(conn, f"DELETE FROM `{table}` WHERE tenant_id=%s", (tenant,))
        print("BYOK browser fixture cleaned up", flush=True)


if __name__ == "__main__":
    main()
