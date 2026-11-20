"""独立 v2 API：状态库、单 worker 状态机与 HTTP 契约。

不执行任何 EDA 工具：worker 用假 runner 直接回放结论，``docker`` 探测被替换成
预置结论；真实仿真与隔离语义由集成测试覆盖。
"""
from __future__ import annotations

import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.v2.app import ApiV2Settings, create_v2_app
from app.api.v2.schemas import V2RunRequest
from app.api.v2.service import V2RunManager, V2RunOutcome
from app.api.v2.store import RunRecord, V2RunStore
from app.errors import (
    ArtifactNotFoundError,
    ConfigurationError,
    TooManyRunsError,
    WorkflowStateError,
)
from app.models.enums import ArtifactKind, ToolStatus
from app.runtime.isolation import DockerProbe
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2.regression import (
    CellSummaryV2,
    GroupVerdictV2,
    RegressionCaseV2,
    RegressionPlanV2,
    RegressionReportV2,
    archive_regression_baseline,
    archive_report,
)

ROOT = repository_root()
DESIGNS = ("fifo", "async_fifo", "apb", "uart", "spi", "axi_lite")
TERMINAL = {"PASSED", "FAILED", "BLOCKED", "INTERRUPTED", "ERROR"}
REGRESSION_RUN = "v2-reg-9001"


def _now() -> datetime:
    return datetime.now(UTC)


def _record(run_id: str, *, status: str = "PENDING", design: str = "fifo") -> RunRecord:
    return RunRecord(
        run_id=run_id,
        design=design,
        status=status,
        request={"design": design, "requirement": "设计一个同步 FIFO"},
        submitted_at=_now(),
    )


def _request() -> V2RunRequest:
    return V2RunRequest(design="fifo", requirement="设计一个 8 位同步 FIFO，深度 16")


def _digest(char: str) -> str:
    return "sha256:" + char * 64


# --------------------------------------------------------------------------- 状态库


def test_store_roundtrip_and_terminal_guard(tmp_path: Path) -> None:
    store = V2RunStore(tmp_path / "state" / "api.sqlite3")
    assert store.schema_version == 1

    store.create(_record("v2-api-0001"))
    with pytest.raises(ConfigurationError):
        store.create(_record("v2-api-0001"))  # 拒绝覆盖历史

    store.mark_running("v2-api-0001", started_at=_now(), isolation={"effective": "docker"})
    with pytest.raises(WorkflowStateError):
        store.mark_running("v2-api-0001", started_at=_now(), isolation={})

    store.finish(
        "v2-api-0001",
        status="PASSED",
        finished_at=_now(),
        errors=({"code": "NOTE", "message": "ok"},),
        history=("done",),
    )
    with pytest.raises(WorkflowStateError):
        store.finish("v2-api-0001", status="FAILED", finished_at=_now())

    record = store.get("v2-api-0001")
    assert record is not None
    assert record.status == "PASSED"
    assert record.isolation == {"effective": "docker"}
    assert record.history == ("done",)
    assert store.count_active() == 0
    assert store.stats() == {"total": 1, "PASSED": 1}
    assert store.get("v2-api-nope") is None


def test_store_rejects_unversioned_tables(tmp_path: Path) -> None:
    path = tmp_path / "foreign.sqlite3"
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE legacy (id INTEGER)")
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(ConfigurationError):
        V2RunStore(path)


def test_store_marks_interrupted_without_inferring_success(tmp_path: Path) -> None:
    store = V2RunStore(tmp_path / "state" / "api.sqlite3")
    store.create(_record("v2-api-0001"))
    store.create(_record("v2-api-0002"))
    store.mark_running("v2-api-0002", started_at=_now(), isolation={})

    assert store.mark_interrupted("服务重启：该运行被中断，状态未知") == 2
    assert store.mark_interrupted("第二次不应再改动") == 0

    for run_id in ("v2-api-0001", "v2-api-0002"):
        record = store.get(run_id)
        assert record is not None
        assert record.status == "INTERRUPTED"
        assert record.errors[-1]["code"] == "INTERRUPTED"
        assert record.history[-1] == "服务重启：该运行被中断，状态未知"
        assert record.report is None  # 不推断成功
    assert store.stats() == {"total": 2, "INTERRUPTED": 2}


# --------------------------------------------------------------------------- 状态机


def _manager(tmp_path: Path, runner, *, max_pending: int = 4) -> V2RunManager:
    return V2RunManager(
        runner=runner,
        artifacts=ArtifactStore(tmp_path / "artifacts"),
        records=V2RunStore(tmp_path / "state" / "api.sqlite3"),
        repo_root=ROOT,
        max_pending=max_pending,
    )


def _await(manager: V2RunManager, run_id: str, *, timeout_s: float = 5.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        detail = manager.get(run_id)
        if detail.status in TERMINAL:
            return detail
        time.sleep(0.02)
    raise AssertionError(f"{run_id} 在 {timeout_s}s 内没有收口")


def test_manager_refuses_parallel_workers(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        V2RunManager(
            runner=lambda payload, run_id: V2RunOutcome(status="PASSED"),
            artifacts=ArtifactStore(tmp_path / "artifacts"),
            records=V2RunStore(tmp_path / "state" / "api.sqlite3"),
            repo_root=ROOT,
            workers=2,
        )


def test_manager_runs_job_on_single_worker(tmp_path: Path) -> None:
    calls: list[str] = []

    def runner(payload: V2RunRequest, run_id: str) -> V2RunOutcome:
        calls.append(f"{payload.design}:{run_id}")
        return V2RunOutcome(status="PASSED", history=("fake:no tools",))

    manager = _manager(tmp_path, runner)
    try:
        submitted = manager.submit(_request())
        detail = _await(manager, submitted.run_id)

        assert detail.status == "PASSED"
        assert detail.history == ["fake:no tools"]  # API 契约为 JSON 数组
        assert detail.request is not None and detail.request.design == "fifo"
        assert detail.counts is None  # 没有仿真证据就不补零
        assert calls == [f"fifo:{submitted.run_id}"]
        assert manager.stats()["passed"] == 1
    finally:
        manager.close()


def test_manager_maps_domain_and_unexpected_failures(tmp_path: Path) -> None:
    cases = (
        (ConfigurationError("缺少 docker"), "BLOCKED", "CONFIGURATION_ERROR"),
        (RuntimeError("boom"), "ERROR", "INTERNAL_ERROR"),
    )
    for index, (error, status, code) in enumerate(cases):
        def runner(payload: V2RunRequest, run_id: str, error=error) -> V2RunOutcome:
            raise error

        manager = _manager(tmp_path / f"case{index}", runner)
        try:
            submitted = manager.submit(_request())
            detail = _await(manager, submitted.run_id)
            assert detail.status == status
            assert detail.errors and detail.errors[0]["code"] == code
            assert detail.report is None
        finally:
            manager.close()


def test_manager_rejects_when_queue_is_full(tmp_path: Path) -> None:
    manager = _manager(
        tmp_path, lambda payload, run_id: V2RunOutcome(status="PASSED"), max_pending=1
    )
    try:
        manager.records.create(_record("v2-api-pending"))
        with pytest.raises(TooManyRunsError):
            manager.submit(_request())
    finally:
        manager.close()


def test_manager_unknown_run_and_missing_report(tmp_path: Path) -> None:
    manager = _manager(tmp_path, lambda payload, run_id: V2RunOutcome(status="BLOCKED"))
    try:
        with pytest.raises(ArtifactNotFoundError):
            manager.get("v2-api-nope")

        submitted = manager.submit(_request())
        detail = _await(manager, submitted.run_id)
        assert detail.status == "BLOCKED"
        with pytest.raises(ArtifactNotFoundError):
            manager.report(submitted.run_id)
        with pytest.raises(ArtifactNotFoundError):
            manager.export(submitted.run_id)
    finally:
        manager.close()


# --------------------------------------------------------------------------- HTTP


def _artifact_runner(store: ArtifactStore):
    def runner(payload: V2RunRequest, run_id: str) -> V2RunOutcome:
        store.put_text(
            run_id=run_id,
            name="fifo_v2_rtl",
            text="module fifo (); endmodule\n",
            kind=ArtifactKind.RTL,
            media_type="text/x-systemverilog",
            filename="fifo.sv",
        )
        return V2RunOutcome(status="PASSED", history=("fake:no tools",))

    return runner


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.api.v2.app.preflight_isolation", lambda **_: None)
    artifacts = ArtifactStore(tmp_path / "artifacts")
    manager = V2RunManager(
        runner=_artifact_runner(artifacts),
        artifacts=artifacts,
        records=V2RunStore(tmp_path / "state" / "api.sqlite3"),
        repo_root=ROOT,
    )
    settings = ApiV2Settings(
        artifacts_root=tmp_path / "artifacts",
        state_db=tmp_path / "state" / "api.sqlite3",
    )
    app = create_v2_app(manager=manager, settings=settings)
    with TestClient(app) as test_client:
        yield test_client, manager


def test_health_reports_configuration_without_running_docker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.api.v2.app.probe_docker",
        lambda executor: DockerProbe(status=ToolStatus.NOT_INSTALLED, detail="测试替身"),
    )
    monkeypatch.delenv("EDA_ISOLATION", raising=False)
    monkeypatch.delenv("EDA_REQUIRE_DOCKER", raising=False)
    monkeypatch.setenv("EDA_ALLOW_UNSAFE_NONE", "1")

    manager = _manager(tmp_path, lambda payload, run_id: V2RunOutcome(status="PASSED"))
    app = create_v2_app(
        manager=manager,
        settings=ApiV2Settings(
            artifacts_root=tmp_path / "artifacts",
            state_db=tmp_path / "state" / "api.sqlite3",
        ),
    )
    with TestClient(app) as test_client:
        payload = test_client.get("/v2/health").json()

    assert payload["status"] == "ok"
    assert payload["auth"] == "none"
    assert payload["designs"] == list(DESIGNS)
    assert payload["isolation"]["effective"] == "none"
    assert payload["isolation"]["unsafe"] is True  # 知情的无隔离运行必须被标注
    assert payload["state"]["schema_version"] == 1


def test_designs_lists_six_registered_profiles(client) -> None:
    test_client, _ = client
    payload = test_client.get("/v2/designs").json()

    assert payload["total"] == 6
    assert [item["design"] for item in payload["items"]] == list(DESIGNS)
    fifo = payload["items"][0]
    assert fifo["level"] == "L0"
    assert fifo["visible_tests"] == 7
    assert fifo["hidden_tests"] == 3
    assert fifo["profile_digest"].startswith("sha256:")
    assert {task["name"] for task in fifo["formal_tasks"]} == {
        "fifo_bmc",
        "fifo_prove",
        "fifo_cover",
    }


def test_submit_run_and_read_artifacts(client) -> None:
    test_client, manager = client
    response = test_client.post(
        "/v2/runs",
        json={"design": "fifo", "requirement": "设计一个 8 位同步 FIFO，深度 16"},
    )
    assert response.status_code == 202
    body = response.json()
    run_id = body["run_id"]
    assert run_id.startswith("v2-")
    assert body["design"] == "fifo"

    detail = _await(manager, run_id)
    assert detail.status == "PASSED"

    items = test_client.get(f"/v2/runs/{run_id}/artifacts").json()
    assert [item["name"] for item in items["items"]] == ["fifo_v2_rtl"]

    download = test_client.get(f"/v2/runs/{run_id}/artifacts/fifo_v2_rtl")
    assert download.status_code == 200
    assert download.content == b"module fifo (); endmodule\n"
    assert download.headers["x-artifact-version"] == "1"
    assert download.headers["etag"].startswith('"sha256:')

    listing = test_client.get("/v2/runs").json()
    assert listing["total"] == 1
    assert listing["items"][0]["run_id"] == run_id


def test_request_rejects_client_supplied_trust(client) -> None:
    test_client, _ = client
    response = test_client.post(
        "/v2/runs",
        json={
            "design": "fifo",
            "requirement": "设计一个 8 位同步 FIFO，深度 16",
            "trusted": True,
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_REQUEST"


def test_unknown_run_and_missing_report_return_404(client) -> None:
    test_client, manager = client
    assert test_client.get("/v2/runs/v2-api-nope").status_code == 404

    response = test_client.post(
        "/v2/runs",
        json={"design": "fifo", "requirement": "设计一个 8 位同步 FIFO，深度 16"},
    )
    run_id = response.json()["run_id"]
    _await(manager, run_id)

    assert test_client.get(f"/v2/runs/{run_id}/report").status_code == 404
    assert test_client.get(f"/v2/runs/{run_id}/export").status_code == 404


def test_token_is_enforced_when_configured(tmp_path: Path) -> None:
    manager = _manager(tmp_path, lambda payload, run_id: V2RunOutcome(status="PASSED"))
    app = create_v2_app(
        manager=manager,
        settings=ApiV2Settings(
            token="s3cret",
            artifacts_root=tmp_path / "artifacts",
            state_db=tmp_path / "state" / "api.sqlite3",
        ),
    )
    with TestClient(app) as test_client:
        assert test_client.get("/v2/designs").status_code == 401
        allowed = test_client.get(
            "/v2/designs", headers={"Authorization": "Bearer s3cret"}
        )
        assert allowed.status_code == 200


# --------------------------------------------------------------------------- 回归路由


def _regression_report(store: ArtifactStore) -> RegressionReportV2:
    rtl = store.put_text(
        run_id=REGRESSION_RUN,
        name="reg_rtl",
        text="module fifo (); endmodule\n",
        kind=ArtifactKind.RTL,
        media_type="text/x-systemverilog",
        filename="fifo.sv",
    )
    plan = RegressionPlanV2(
        cases=(
            RegressionCaseV2(case_id="fifo_golden", design="fifo", rtl=rtl, expected="PASSED"),
        ),
        suites=("visible",),
        seeds=(7,),
        repetitions=1,
        require_full_ladder=False,
    )
    summary = CellSummaryV2(
        repetition=1,
        status="PASSED",
        tests=7,
        failures=0,
        skipped=0,
        rtl_checksum=_digest("1"),
        verification_digest=_digest("2"),
    )
    group = GroupVerdictV2(
        case_id="fifo_golden",
        design="fifo",
        suite="visible",
        seed=7,
        expected="PASSED",
        status="PASSED",
        rtl_checksum=_digest("1"),
        verification_digest=_digest("2"),
        candidate_digest=_digest("3"),
        environment_complete=True,
        observations=(summary,),
    )
    return RegressionReportV2(run_id=REGRESSION_RUN, plan=plan, groups=(group,), status="PASSED")


def test_regression_compare_and_baseline_routes(client) -> None:
    test_client, manager = client
    store = manager.artifacts
    report = _regression_report(store)
    report_ref = archive_report(store, run_id=REGRESSION_RUN, report=report)
    _, baseline_ref = archive_regression_baseline(
        store, run_id=REGRESSION_RUN, report=report
    )

    compared = test_client.post(
        "/v2/regression/compare",
        json={
            "report": report_ref.model_dump(mode="json"),
            "baseline": baseline_ref.model_dump(mode="json"),
        },
    )
    assert compared.status_code == 200
    body = compared.json()
    assert body["report_run_id"] == REGRESSION_RUN
    assert body["summary"] == {"STILL_PASSING": 1}
    assert body["blocking"] == []

    promoted = test_client.post(
        "/v2/regression/baseline", json={"report": report_ref.model_dump(mode="json")}
    )
    assert promoted.status_code == 200
    promoted_body = promoted.json()
    assert promoted_body["run_id"] == REGRESSION_RUN
    assert promoted_body["entries"][0]["case_id"] == "fifo_golden"
    assert promoted_body["artifact"]["name"] == "v2_regression_baseline"
