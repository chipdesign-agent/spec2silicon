"""P5c HTTP 权限、CSRF、建账与续跑的边界；域服务 Mock，不声称 EDA 执行。"""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI

from app.api.v3.deps import get_context, get_identity
from app.api.v3.unified_debug import register_unified_debug_routes
from app.errors import AuthenticationError
from app.security.authorization import Action
from app.security.scope import Role
from app.security.session import CSRF_HEADER
from tests.support.ide_api import ACTOR, BASE, ide_client, workspace_scope
from tests.unit.test_unified_debug import execution

URL = f"{BASE}/runs/{'1' * 32}/debug"


def app_services():
    app, runs, service = FastAPI(), Mock(), Mock()
    runs.get.return_value = SimpleNamespace(run_id="1" * 32, scope=workspace_scope())
    state = execution().model_copy(update={"status": "QUEUED"})
    for name in ("start", "get", "execute", "cancel"):
        getattr(service, name).return_value = state
    service.trace.return_value = {"simulation_verdict": None, "requires_approval": True}
    register_unified_debug_routes(app, runs=runs, service=service)
    return app, runs, service


def test_start_only_creates_execution_and_resume_is_explicit():
    app, runs, service = app_services()
    with ide_client(app) as (client, audit):
        assert client.post(URL, json={"stage_id": "simulation"}).status_code == 202
        service.start.assert_called_once_with(scope=workspace_scope(), run_id="1" * 32,
                                               stage_id="simulation", actor=ACTOR)
        service.execute.assert_not_called()
        assert client.post(URL + "/resume").status_code == 200
        assert client.post(URL + "/cancel").status_code == 200
        assert client.get(URL).status_code == 200
        assert client.get(URL + "/trace").json()["simulation_verdict"] is None
    assert Action.REVIEW_PATCH in audit.actions() and Action.DOWNLOAD_ARTIFACT in audit.actions()
    assert runs.get.call_args.kwargs["scope"] == workspace_scope()
    service.execute.assert_called_once()
    service.cancel.assert_called_once()


@pytest.mark.parametrize("suffix,payload", [("", {"stage_id": "simulation"}), ("/resume", None), ("/cancel", None)])
def test_viewer_cannot_start_resume_or_cancel(suffix, payload):
    app, _, service = app_services()
    with ide_client(app, role=Role.VIEWER) as (client, _):
        response = client.post(URL + suffix, json=payload)
        assert response.status_code == 403
        assert client.get(URL).status_code == 200
    assert not service.start.called and not service.execute.called and not service.cancel.called


@pytest.mark.parametrize("method,suffix", [("get", ""), ("get", "/trace"), ("post", "/resume"), ("post", "/cancel")])
def test_missing_or_cross_scope_run_never_reaches_debug_service(method, suffix):
    app, runs, service = app_services()
    runs.get.return_value = None
    with ide_client(app) as (client, _):
        assert getattr(client, method)(URL + suffix).status_code == 404
    assert service.mock_calls == []


@pytest.mark.parametrize("suffix,payload", [("", {"stage_id": "simulation"}), ("/resume", None), ("/cancel", None)])
def test_cookie_writes_require_csrf(suffix, payload):
    app, _, service = app_services()
    with ide_client(app) as (client, _):
        identity = app.dependency_overrides[get_identity]()
        context = app.dependency_overrides[get_context]()
        session = SimpleNamespace(csrf_token="test-csrf")
        sessions = Mock()

        def verify_csrf(record, header):
            assert record is session
            if header != session.csrf_token:
                raise AuthenticationError("CSRF token missing or invalid")

        sessions.verify_csrf.side_effect = verify_csrf
        app.dependency_overrides[get_identity] = lambda: identity.model_copy(
            update={"via": "cookie", "session": session}
        )
        app.dependency_overrides[get_context] = lambda: replace(context, sessions=sessions)
        assert client.post(URL + suffix, json=payload).status_code == 401
        assert client.post(URL + suffix, json=payload, headers={CSRF_HEADER: "wrong"}).status_code == 401
        assert service.mock_calls == []
        assert client.post(URL + suffix, json=payload, headers={CSRF_HEADER: "test-csrf"}).status_code in (200, 202)


def test_worker_lifespan_preserves_existing_context_and_joins(monkeypatch):
    from contextlib import asynccontextmanager

    from fastapi.testclient import TestClient

    import app.api.v3.unified_debug as module

    order = []

    @asynccontextmanager
    async def previous(app):
        order.append("enter")
        yield {"test": True}
        order.append("exit")

    app = FastAPI(lifespan=previous)
    worker = Mock()
    worker.start.side_effect = lambda: order.append("start")
    worker.close.side_effect = lambda: order.append("close")
    factory = Mock(return_value=worker)
    monkeypatch.setattr(module, "DebugWorker", factory)
    module.install_debug_worker(app, service=Mock(), authorize=Mock())
    factory.assert_not_called()
    with TestClient(app):
        assert order == ["enter", "start"]
        assert app.state.debug_worker is worker
    assert order == ["enter", "start", "close", "exit"]


@pytest.mark.parametrize("revocation", ["role", "credential", "subject"])
def test_resume_reauthenticates_between_graph_nodes(monkeypatch, revocation):
    import app.api.v3.unified_debug as module

    app, _, service = app_services()
    with ide_client(app) as (client, _):
        identity = app.dependency_overrides[get_identity]()
        if revocation == "role":
            later = identity.model_copy(update={"principal": identity.principal.model_copy(update={"bindings": ()})})
        elif revocation == "subject":
            later = identity.model_copy(update={
                "principal": identity.principal.model_copy(update={"subject": "user:other"}),
            })
        else:
            later = AuthenticationError("测试凭据已撤销")
        refresh = Mock(side_effect=[identity, later])
        monkeypatch.setattr(module, "get_identity", refresh)

        def execute(**kwargs):
            kwargs["authorize"](execution())
            kwargs["authorize"](execution())
            pytest.fail("撤权后不允许继续执行")

        service.execute.side_effect = execute
        response = client.post(URL + "/resume")
        assert response.status_code in (401, 403, 404)
        assert refresh.call_count == 2


def test_debug_payload_does_not_accept_model_commands():
    app, _, service = app_services()
    with ide_client(app) as (client, _):
        response = client.post(URL, json={"stage_id": "simulation", "command": "arbitrary"})
        assert response.status_code == 422
    assert service.mock_calls == []
