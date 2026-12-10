"""v3 Canvas advice 路由：工作区授权、Cookie CSRF 与只读建议边界。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.agent.llm import ScriptedLLM
from app.api.v3.canvas import register_canvas_routes
from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.canvas.advice import CanvasAdviceRequest, advise
from app.errors import AuthenticationError, ChipDesignError
from app.persistence.platform_db import PlatformDatabase
from app.runtime.workspace import repository_root
from app.security.authorization import (
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.security.session import SessionRecord, SessionService

ACTOR = "user:alice"
BASE = "/api/v3/workspaces/acme/chip/main/canvas/advice"
ROOT = repository_root()

REQUEST = CanvasAdviceRequest.model_validate({
    "design": "fifo",
    "focus_module_id": "m1",
    "question": "Review this block.",
    "modules": [{
        "id": "m1",
        "name": "counter",
        "kind": "register",
        "width": 4,
        "ports": [{"id": "p1", "name": "q", "direction": "output", "width": 4}],
    }],
    "nets": [],
})

VALID = (
    '{"summary":"The diagram has one output block.","items":[{'
    '"title":"Check the reset policy","detail":"No reset is shown in this diagram.",'
    '"severity":"warning","basis":"wiring"}]}'
)
VIEW = advise(REQUEST, env={}, root=ROOT, llm=ScriptedLLM([VALID]))


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


class _Directory:
    def __init__(self, role: Role) -> None:
        self.role = role
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return (RoleBinding(scope=_scope(), role=self.role),) if subject == ACTOR else ()

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return WorkspaceVisibility.PRIVATE if scope == _scope() else None

    def scope_exists(self, scope: ResourceScope) -> bool:
        return scope == _scope()

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)


class _Spaces:
    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        assert (tenant, project, workspace) == ("acme", "chip", "main")
        return _scope()


@contextmanager
def _client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    role: Role = Role.DEVELOPER,
    cookie: bool = True,
) -> Iterator[tuple[TestClient, Mock, Mock]]:
    scope = _scope()
    principal = Principal(
        subject=ACTOR,
        kind=PrincipalKind.USER,
        issuer="fixture",
        bindings=(RoleBinding(scope=scope, role=role),),
    )
    session = SessionRecord(
        token_hash="sha256:" + "1" * 64,
        csrf_token="csrf-token",
        subject=ACTOR,
        kind=PrincipalKind.USER,
        issuer="fixture",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    identity = Identity(
        principal=principal,
        session=session if cookie else None,
        via="session" if cookie else "service_token",
    )
    directory = _Directory(role)
    database = Mock(spec=PlatformDatabase)
    sessions = Mock(spec=SessionService)

    def verify_csrf(record: SessionRecord, header: str | None) -> None:
        assert record is session
        if header != record.csrf_token:
            raise AuthenticationError("CSRF token missing or invalid")

    sessions.verify_csrf.side_effect = verify_csrf
    context = EnterpriseContext(
        settings=EnterpriseSettings(),
        database=database,
        directory=cast(Any, directory),
        spaces=cast(Any, _Spaces()),
        sessions=sessions,
        authz=AuthorizationService(directory),
        tokens=cast(Any, None),
        artifacts=cast(Any, None),
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=cast(Any, None),
    )
    advice = Mock(return_value=VIEW)
    monkeypatch.setattr("app.api.v3.canvas.advise", advice)
    app = FastAPI()
    register_canvas_routes(app, database=database)

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: identity
    with TestClient(app) as client:
        yield client, advice, sessions


def _payload() -> dict[str, object]:
    return REQUEST.model_dump(mode="json")


def test_cookie_advice_requires_csrf_before_calling_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _client(monkeypatch) as (client, advice, sessions):
        missing = client.post(BASE, json=_payload())
        wrong = client.post(BASE, json=_payload(), headers={"X-CSRF-Token": "wrong"})

    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert advice.call_count == 0
    assert sessions.verify_csrf.call_count == 2


def test_cookie_advice_accepts_csrf_and_authorizes_workspace_refinement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _client(monkeypatch) as (client, advice, sessions):
        response = client.post(
            BASE,
            json=_payload(),
            headers={"X-CSRF-Token": "csrf-token", "X-Request-ID": "canvas-advice"},
        )

    assert response.status_code == 200, response.text
    assert response.json()["generated"] is True
    assert response.json()["disclaimer"]
    advice.assert_called_once()
    assert advice.call_args.args == (REQUEST,)
    sessions.verify_csrf.assert_called_once()


def test_viewer_cannot_request_canvas_advice(monkeypatch: pytest.MonkeyPatch) -> None:
    with _client(monkeypatch, role=Role.VIEWER) as (client, advice, _):
        response = client.post(
            BASE,
            json=_payload(),
            headers={"X-CSRF-Token": "csrf-token"},
        )

    assert response.status_code == 403
    advice.assert_not_called()


def test_service_token_advice_does_not_require_browser_csrf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _client(monkeypatch, cookie=False) as (client, advice, sessions):
        response = client.post(BASE, json=_payload())

    assert response.status_code == 200, response.text
    advice.assert_called_once()
    sessions.verify_csrf.assert_not_called()
