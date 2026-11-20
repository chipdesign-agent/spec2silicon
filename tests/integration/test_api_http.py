"""Phase 6 集成测试：HTTP 契约（TestClient + 假 runner，不跑真实仿真）。

真实 EDA 的端到端路径在 ``tests/e2e/test_api_e2e.py``；本文件只验证 HTTP 层：
状态码、统一错误体、鉴权、工件下载与 checksum 头。
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.app import ApiSettings, create_app
from app.api.service import RunManager, RunOutcome
from app.errors import ConfigurationError
from app.models.enums import ArtifactKind, RunStatus
from app.storage.artifact_store import ArtifactStore

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"

pytestmark = pytest.mark.integration

#: API 提交默认 fail-closed；本文件测的是 HTTP 契约（假 runner），走“显式降级”路径。
#: fail-closed 本身的断言在 ``tests/integration/test_api_fail_closed.py``。
ALLOW_UNSAFE_ENV = "EDA_ALLOW_UNSAFE_NONE"


@pytest.fixture(autouse=True)
def _explicit_unsafe_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOW_UNSAFE_ENV, "1")


BODY = {
    "requirement": "设计一个同步 FIFO：DATA_WIDTH=8，DEPTH=16，同步高有效复位",
    "spec": "spec.yaml",
    "rtl": "rtl/fifo.sv",
}
REPORT = {"simulation": {"counts": {"tests": 7, "failures": 0, "skipped": 0}}}


def _passing(request, run_id: str) -> RunOutcome:
    return RunOutcome(status=RunStatus.PASSED, report=REPORT, history=("stub: 通过",))


def _with_artifact(store: ArtifactStore):
    def runner(request, run_id: str) -> RunOutcome:
        store.put_text(
            run_id=run_id,
            name="fifo_results",
            text='<testsuite tests="7" failures="0"/>',
            kind=ArtifactKind.RESULTS_XML,
            media_type="application/xml",
            filename="results.xml",
        )
        return RunOutcome(status=RunStatus.PASSED, report=REPORT, history=("stub: 通过",))

    return runner


@contextmanager
def _api(
    store: ArtifactStore, *, runner=_passing, token: str = ""
) -> Iterator[TestClient]:
    manager = RunManager(runner=runner, store=store, example_dir=EXAMPLE_DIR)
    settings = ApiSettings(
        token=token, example_dir=EXAMPLE_DIR, artifacts_root=store.root
    )
    app = create_app(manager=manager, settings=settings)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        manager.close()


def _wait_http(
    client: TestClient,
    run_id: str,
    *,
    timeout: float = 10.0,
    headers: dict[str, str] | None = None,
) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/runs/{run_id}", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        if body["status"] not in ("PENDING", "RUNNING"):
            return body
        time.sleep(0.01)
    raise AssertionError(f"run {run_id} 未在 {timeout}s 内收口")


# --------------------------------------------------------------------------- health


def test_health_reports_tools_isolation_and_auth(store: ArtifactStore) -> None:
    with _api(store) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["auth"] == "none"
    assert body["isolation"]["effective"] in {"none", "docker"}
    assert set(body["tools"]) == {"verilator", "make", "docker"}
    assert body["tools"]["docker"]["status"] in {"OK", "NOT_INSTALLED", "ERROR"}
    assert body["llm"]["config_status"] in {"OK", "NOT_CONFIGURED"}
    assert set(body["runs"]) == {"total", "pending", "running"}


def test_health_is_open_even_with_token(store: ArtifactStore) -> None:
    with _api(store, token="s3cret") as client:
        assert client.get("/health").status_code == 200
        assert client.get("/health").json()["auth"] == "token"


# --------------------------------------------------------------------------- 主流程


def test_submit_poll_report_and_download(store: ArtifactStore) -> None:
    with _api(store, runner=_with_artifact(store)) as client:
        created = client.post("/runs", json=BODY)
        assert created.status_code == 202, created.text
        run_id = created.json()["run_id"]
        assert created.json()["status"] == "PENDING"

        detail = _wait_http(client, run_id)
        assert detail["status"] == "PASSED"
        assert detail["counts"] == "tests=7 failures=0 skipped=0"
        assert detail["artifact_count"] == 1

        report = client.get(f"/runs/{run_id}/report")
        assert report.status_code == 200
        assert report.json()["simulation"]["counts"]["tests"] == 7

        listing = client.get(f"/runs/{run_id}/artifacts").json()
        assert listing["total"] == 1
        artifact = listing["items"][0]
        assert artifact["filename"] == "results.xml"
        assert artifact["checksum"].startswith("sha256:")

        download = client.get(f"/runs/{run_id}/artifacts/{artifact['name']}")
        assert download.status_code == 200
        assert download.headers["x-artifact-checksum"] == artifact["checksum"]
        assert download.headers["x-artifact-version"] == str(artifact["version"])
        assert download.headers["content-type"].startswith("application/xml")
        assert b"testsuite" in download.content

        missing_version = client.get(
            f"/runs/{run_id}/artifacts/{artifact['name']}", params={"version": 9}
        )
        assert missing_version.status_code == 404


def test_run_list_and_limit_validation(store: ArtifactStore) -> None:
    with _api(store) as client:
        run_id = client.post("/runs", json=BODY).json()["run_id"]
        _wait_http(client, run_id)

        listing = client.get("/runs", params={"limit": 1}).json()
        assert listing["total"] == 1
        assert listing["items"][0]["run_id"] == run_id

        assert client.get("/runs", params={"limit": 0}).status_code == 422
        assert client.get("/runs", params={"limit": 201}).status_code == 422


# --------------------------------------------------------------------------- 鉴权


def test_token_auth_required_for_run_endpoints(store: ArtifactStore) -> None:
    with _api(store, token="s3cret") as client:
        assert client.post("/runs", json=BODY).status_code == 401
        wrong = client.post("/runs", json=BODY, headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 401
        assert wrong.json()["code"] == "UNAUTHORIZED"
        assert client.get("/runs").status_code == 401

        ok = client.post(
            "/runs", json=BODY, headers={"Authorization": "Bearer s3cret"}
        )
        assert ok.status_code == 202
        run_id = ok.json()["run_id"]
        detail = _wait_http(client, run_id, headers={"Authorization": "Bearer s3cret"})
        assert detail["status"] == "PASSED"


# --------------------------------------------------------------------------- 错误体


def test_validation_errors_use_unified_body(store: ArtifactStore) -> None:
    with _api(store) as client:
        short = client.post("/runs", json={"requirement": "太短"})
        assert short.status_code == 422
        assert short.json()["code"] == "INVALID_REQUEST"
        assert short.json()["context"]["errors"]

        escaped = client.post("/runs", json={**BODY, "rtl": "../fifo.sv"})
        assert escaped.status_code == 422
        assert escaped.json()["code"] == "INVALID_REQUEST"
        assert escaped.json()["context"]["field"] == "rtl"

        unknown_field = client.post("/runs", json={**BODY, "nope": 1})
        assert unknown_field.status_code == 422


def test_unknown_run_and_route(store: ArtifactStore) -> None:
    with _api(store) as client:
        missing = client.get("/runs/api-missing")
        assert missing.status_code == 404
        assert missing.json()["code"] == "ARTIFACT_NOT_FOUND"

        route = client.get("/nope")
        assert route.status_code == 404
        assert route.json()["code"] == "HTTP_ERROR"


def test_report_missing_for_unfinished_run(store: ArtifactStore) -> None:
    store.put_json(run_id="cli-run-0002", name="fifo_results", payload={"tests": 7})
    with _api(store) as client:
        detail = client.get("/runs/cli-run-0002")
        assert detail.status_code == 200
        assert detail.json()["status"] == "UNKNOWN"

        report = client.get("/runs/cli-run-0002/report")
        assert report.status_code == 404
        assert report.json()["code"] == "ARTIFACT_NOT_FOUND"


def test_artifact_name_validation(store: ArtifactStore) -> None:
    with _api(store, runner=_with_artifact(store)) as client:
        run_id = client.post("/runs", json=BODY).json()["run_id"]
        _wait_http(client, run_id)

        illegal = client.get(f"/runs/{run_id}/artifacts/.hidden")
        assert illegal.status_code == 400
        assert illegal.json()["code"] == "ARTIFACT_NAME_ERROR"

        unknown = client.get(f"/runs/{run_id}/artifacts/nope")
        assert unknown.status_code == 404


def test_blocked_run_reports_error_body(store: ArtifactStore) -> None:
    def runner(request, run_id):
        raise ConfigurationError("LLM 未配置", missing=["LLM_API_KEY"])

    with _api(store, runner=runner) as client:
        run_id = client.post("/runs", json=BODY).json()["run_id"]
        detail = _wait_http(client, run_id)
        assert detail["status"] == "BLOCKED"
        assert detail["errors"][0]["code"] == "CONFIGURATION_ERROR"
        assert client.get(f"/runs/{run_id}/report").status_code == 404
