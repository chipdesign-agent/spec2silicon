from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3 import model_connections, physical_risk
from app.api.v3.deps import get_context, get_identity, require_csrf
from app.errors import ChipDesignError
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.physical_risk import PhysicalRiskAdvice, PhysicalRiskDraft, RiskAdviceItem


def test_physical_review_is_scoped_and_requires_csrf_and_artifact_access(monkeypatch):
    scope = SimpleNamespace(tenant="acme")
    authz = Mock()
    identity = SimpleNamespace(principal=object())
    context = SimpleNamespace(authz=authz)
    run = SimpleNamespace(design_id="d" * 32, revision_id="r" * 32, status="pending", report=None)
    runs = Mock()
    runs.get.return_value = run
    monkeypatch.setattr(physical_risk, "_workspace_scope", lambda *args: scope)
    selection = object()
    selected = Mock(return_value=selection)
    monkeypatch.setattr(model_connections, "web_selection", selected)

    def review(evidence, question, **kwargs):
        assert kwargs["rtl_excerpt"] is None
        assert kwargs["selection"] is selection and kwargs["env"] == {}
        return PhysicalRiskAdvice(evidence=evidence, provenance="test", mode="scripted",
            advice=PhysicalRiskDraft(summary="Review", items=(RiskAdviceItem(title="Inspect",
                explanation="Check evidence", next_step="Run analysis", evidence=()),)))

    monkeypatch.setattr(physical_risk, "review_physical", review)
    app = FastAPI()
    physical_risk.register_physical_risk_routes(app, runs=runs, database=Mock(), artifacts=Mock())
    app.dependency_overrides[get_identity] = lambda: identity
    app.dependency_overrides[get_context] = lambda: context
    csrf = Mock(return_value=identity)
    app.dependency_overrides[require_csrf] = lambda: csrf()

    @app.exception_handler(ChipDesignError)
    async def handle_error(request, exc):
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    path = f"/api/v3/workspaces/acme/chip/main/designs/{'d' * 32}/physical-runs/{'a' * 32}/risk-review"
    with TestClient(app) as client:
        assert client.get(path).status_code == 200
        assert authz.authorize.call_args.args[2] == Action.VIEW_EXECUTION
        assert client.post(path, json={"question": "Review timing"}).status_code == 200
        csrf.assert_called_once()
        assert selected.call_args.kwargs["categories"] == ("reports",)
        assert authz.authorize.call_args.args[2] == Action.DOWNLOAD_ARTIFACT
        runs.get.assert_called_with(scope=scope, run_id="a" * 32)
        run.design_id = "other"
        assert client.get(path).status_code == 404
        assert client.post(path, json={"question": "Review timing"}).status_code == 404


def test_manual_preview_checks_baseline_without_model_or_rtl_body(monkeypatch):
    from app.design import asset_revision_service
    from app.tools.eda.physical_changes import Baseline

    digest = "sha256:" + "a" * 64
    run = SimpleNamespace(design_id="d" * 32, revision_id="r" * 32, status="succeeded",
                          report=None, params={"rtl_ref": {"checksum": digest}})
    runs, artifacts, selection, revisions = Mock(), Mock(), Mock(), Mock()
    runs.get.return_value = run
    source = SimpleNamespace(entry_file="top.v", files=[SimpleNamespace(
        path="top.v", artifact=SimpleNamespace(checksum=digest))])
    revisions.return_value.documents.return_value = (source, None)
    monkeypatch.setattr(asset_revision_service, "AssetRevisionService", revisions)
    monkeypatch.setattr(model_connections, "web_selection", selection)
    monkeypatch.setattr(physical_risk, "_workspace_scope", lambda *args: object())
    monkeypatch.setattr(physical_risk, "baseline_for", lambda record, region, path: Baseline(
        baseline_run_id="a" * 32, design_id=record.design_id, revision_id=record.revision_id,
        top="top", rtl_path=path, platform="sky130hd", clock_port="clk", region=region,
        before={"core_utilization": 20, "clock_period_ns": 100}))
    app = FastAPI()
    physical_risk.register_physical_risk_routes(app, runs=runs, database=Mock(), artifacts=artifacts)
    app.dependency_overrides[get_context] = lambda: SimpleNamespace(authz=Mock())
    app.dependency_overrides[require_csrf] = lambda: SimpleNamespace(principal=object())

    @app.exception_handler(ChipDesignError)
    async def handle_error(request, exc):
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    path = f"/api/v3/workspaces/acme/chip/main/designs/{run.design_id}/physical-runs/{'a' * 32}/risk-review"
    body = {"intent": "manual", "utilization_delta": 1, "region": {"def_checksum": digest,
            "um_per_dbu": 0.001, "bbox_dbu": {"minX": 0, "minY": 0, "maxX": 1, "maxY": 1}}}
    with TestClient(app) as client:
        result = client.post(path, json=body).json()
        assert result["mode"] == "no AI" and not result["rtl_included"]
        assert result["proposal"]["after"] == {"core_utilization": 21, "clock_period_ns": 100}
        for delta in (0, -1, 6, True, "1"):
            assert client.post(path, json={**body, "utilization_delta": delta}).status_code in (400, 422)
        assert client.post(path, json={**body, "include_rtl": True}).status_code == 422
        run.params["rtl_ref"]["checksum"] = "sha256:" + "b" * 64
        assert client.post(path, json=body).status_code == 409
    selection.assert_not_called()
    artifacts.read_bytes.assert_not_called()


def test_upload_download_and_run_binding(monkeypatch, tmp_path):
    scope = ResourceScope.workspace_scope("acme", "chip", "main", "user:alice")
    identity = SimpleNamespace(principal=SimpleNamespace(subject="user:alice"))
    authz = Mock()
    context = SimpleNamespace(authz=authz)
    runs = Mock()
    runs.get.return_value = SimpleNamespace(design_id="d" * 32, revision_id="r" * 32,
                                            status="pending", report=None)
    monkeypatch.setattr(physical_risk, "_workspace_scope", lambda *args: scope)
    app = FastAPI()
    physical_risk.register_physical_risk_routes(app, runs=runs, database=Mock(), artifacts=ArtifactStore(tmp_path))
    app.dependency_overrides[get_identity] = lambda: identity
    app.dependency_overrides[require_csrf] = lambda: identity
    app.dependency_overrides[get_context] = lambda: context

    @app.exception_handler(ChipDesignError)
    async def handle_error(request, exc):
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    path = f"/api/v3/workspaces/acme/chip/main/designs/{'d' * 32}/physical-runs/{'a' * 32}/risk-review/evidence"
    with TestClient(app) as client:
        response = client.post(path, params={"category": "ir_em", "source": "tool_estimate",
                                             "filename": "rail.rpt", "conditions": "SS"}, content=b"rail data")
        assert response.status_code == 201
        assert authz.authorize.call_args.args[2] == Action.MODIFY_RUN
        item = response.json()
        assert client.get(path).json()[0]["checksum"] == item["checksum"]
        download = client.get(path + "/" + item["id"])
        assert download.content == b"rail data"
        assert download.headers["x-artifact-checksum"] == item["checksum"]
        assert authz.authorize.call_args.args[2] == Action.DOWNLOAD_ARTIFACT
        runs.get.return_value.design_id = "other"
        assert client.get(path + "/" + item["id"]).status_code == 404
