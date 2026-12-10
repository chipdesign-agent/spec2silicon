"""P5 审批 HTTP 契约、只读谱系与下载权限；不代替真实存储/仿真验收。"""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI

from app.api.v3.deps import get_context, get_identity
from app.api.v3.unified_patches import register_unified_patch_routes
from app.errors import AuthenticationError
from app.security.authorization import Action
from app.security.scope import Role
from app.security.session import CSRF_HEADER
from app.verification.patch_models import DecisionOutcome, PatchAction
from tests.support.ide_api import ACTOR, BASE, ide_client, workspace_scope
from tests.unit.test_patch_models import ID1, ID2, _decision, _edge, _proposal

URL = f"{BASE}/runs/{ID1}"
PATCH = f"{URL}/patches/{ID1}"


def app_services():
    app, runs, store, service = FastAPI(), Mock(), Mock(), Mock()
    proposal = _proposal(scope=workspace_scope())
    runs.get.return_value = SimpleNamespace(run_id=ID1, scope=workspace_scope())
    store.get.return_value = proposal
    store.list_for_run.return_value = (proposal,)
    store.list_decisions.return_value = ()
    store.children.return_value = ()
    store.lineage_by_child.return_value = None
    for name in ("patch_bytes", "trace_bytes", "diff_bytes"):
        getattr(service, name).return_value = (proposal.patch_ref, b"test bytes")
    register_unified_patch_routes(app, runs=runs, store=store, service=service)
    return app, runs, store, service


def test_metadata_adds_derived_fields_without_mutating_persistent_proposal():
    app, _, store, _ = app_services()
    proposal = store.get.return_value
    original = proposal.model_dump(mode="json")
    with ide_client(app) as (client, _):
        body = client.get(PATCH).json()
        trace = client.get(URL + "/agent-trace").json()
    assert trace["entries"] == [body]
    assert trace["debug"] is None and trace["parent"] is None
    assert body["proposal_checksum"] == proposal.checksum
    assert body["protected_checksum"] == proposal.protected_checksum
    assert body["approval_deadline"] == proposal.approval_deadline.isoformat().replace("+00:00", "Z")
    assert body["proposal"] == original
    assert "approval_deadline" not in original
    assert proposal.model_dump(mode="json") == original


def test_child_trace_returns_parent_and_checks_scope():
    app, runs, store, _ = app_services()
    runs.get.return_value = SimpleNamespace(run_id=ID2, scope=workspace_scope())
    store.list_for_run.return_value = ()
    edge = _edge(scope=workspace_scope())
    store.lineage_by_child.return_value = edge
    with ide_client(app) as (client, _):
        body = client.get(f"{BASE}/runs/{ID2}/agent-trace").json()
    assert body["parent"] == edge.model_dump(mode="json")
    assert body["entries"] == []
    store.lineage_by_child.assert_called_once_with(scope=workspace_scope(), child_run_id=ID2)


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize("reason,status", [("CAS_MISMATCH", 412), ("RUN_CANCELED", 409)])
def test_refused_decision_keeps_machine_reason_and_authoritative_version(action, reason, status):
    app, _, store, service = app_services()
    decision = _decision(scope=workspace_scope(), action=PatchAction(action),
                         outcome=DecisionOutcome.REFUSED, reason_code=reason)
    service.decide.return_value = (decision, store.get.return_value)
    with ide_client(app) as (client, audit):
        response = client.post(PATCH + "/" + action, json={"expected_version": 0, "comment": "review"})
    assert response.status_code == status
    assert response.json()["decision"]["reason_code"] == reason
    assert response.json()["proposal"]["decision_version"] == 0
    assert service.decide.call_args.kwargs["actor"] == ACTOR
    assert service.decide.call_args.kwargs["expected_version"] == 0
    assert Action.REVIEW_PATCH in audit.actions()


@pytest.mark.parametrize("suffix,payload", [
    ("/approve", {"expected_version": 0}), ("/reject", {"expected_version": 0}),
])
def test_viewer_can_read_but_cannot_decide(suffix, payload):
    app, _, _, service = app_services()
    with ide_client(app, role=Role.VIEWER) as (client, _):
        assert client.get(PATCH).status_code == 200
        assert client.post(PATCH + suffix, json=payload).status_code == 403
        assert client.post(URL + "/reverify", json={"proposal_id": ID1}).status_code == 403
    assert service.mock_calls == []


@pytest.mark.parametrize("suffix", ["/patch", "/trace", "/diff?path=rtl/fifo.sv"])
def test_downloads_require_explicit_artifact_authorization(suffix):
    app, _, store, service = app_services()
    with ide_client(app) as (client, audit):
        response = client.get(PATCH + suffix)
    assert response.status_code == 200
    assert response.content == b"test bytes"
    assert response.headers["X-Artifact-Checksum"] == store.get.return_value.patch_ref.checksum
    assert response.headers["X-Artifact-Version"] == "1"
    assert Action.DOWNLOAD_ARTIFACT in audit.actions()
    assert service.mock_calls[0].kwargs["scope"] == workspace_scope()


@pytest.mark.parametrize("suffix", ["/agent-trace", f"/patches/{ID1}", f"/patches/{ID1}/patch"])
def test_absent_or_cross_scope_run_cannot_read_patch(suffix):
    app, runs, store, service = app_services()
    runs.get.return_value = None
    with ide_client(app) as (client, _):
        assert client.get(URL + suffix).status_code == 404
    assert store.mock_calls == [] and service.mock_calls == []


def test_proposal_for_other_run_is_hidden():
    app, _, store, _ = app_services()
    store.get.return_value = _proposal().model_copy(update={"run_id": ID2})
    with ide_client(app) as (client, _):
        assert client.get(PATCH).status_code == 404


def test_cookie_decision_requires_csrf():
    app, _, store, service = app_services()
    service.decide.return_value = (_decision(), store.get.return_value)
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
        assert client.post(PATCH + "/approve", json={"expected_version": 0}).status_code == 401
        service.decide.assert_not_called()
        assert client.post(PATCH + "/approve", json={"expected_version": 0},
                           headers={CSRF_HEADER: "test-csrf"}).status_code == 200
