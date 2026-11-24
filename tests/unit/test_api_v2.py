"""独立 v2 API：状态库、单 worker 状态机与 HTTP 契约。

不执行任何 EDA 工具：worker 用假 runner 直接回放结论，``docker`` 探测被替换成
预置结论；真实仿真与隔离语义由集成测试覆盖。
"""
from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.v2.app import CORS_ORIGINS_ENV, ApiV2Settings, create_v2_app
from app.api.v2.schemas import InlineRTLInput, V2RunRequest
from app.api.v2.service import V2RunManager, V2RunOutcome
from app.errors import (
    ArtifactNotFoundError,
    ConfigurationError,
    StorageBackendError,
    TooManyRunsError,
    WorkflowStateError,
)
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, ToolStatus
from app.models.run_record import RunRecord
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
from tests.support.memory_run_store import MemoryRunStore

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


class _UnavailableBackend:
    name = "unavailable-minio"

    def get(self, key: str) -> bytes:
        del key
        raise StorageBackendError("MinIO 不可用", detail="connection refused")


class _StaticIndex:
    name = "static-mysql"

    def __init__(self, refs: tuple[ArtifactRef, ...]) -> None:
        self._refs = refs

    def list_run(self, run_id: str) -> list[ArtifactRef]:
        return [ref for ref in self._refs if ref.run_id == run_id]

    def versions(self, run_id: str, name: str) -> list[ArtifactRef]:
        return sorted(
            (ref for ref in self._refs if ref.run_id == run_id and ref.name == name),
            key=lambda ref: ref.version,
        )


# --------------------------------------------------------------------------- 状态库


def test_store_roundtrip_and_terminal_guard(tmp_path: Path) -> None:
    store = MemoryRunStore()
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


def test_store_rejects_non_pending_create() -> None:
    store = MemoryRunStore()
    with pytest.raises(WorkflowStateError):
        store.create(_record("v2-api-invalid", status="RUNNING"))


def test_store_marks_interrupted_without_inferring_success(tmp_path: Path) -> None:
    store = MemoryRunStore()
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
        records=MemoryRunStore(),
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
            records=MemoryRunStore(),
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
        records=MemoryRunStore(),
        repo_root=ROOT,
    )
    settings = ApiV2Settings(artifacts_root=tmp_path / "artifacts")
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
    assert payload["state"]["cors_origins"] == []  # 默认不放行任何跨域来源


def test_designs_lists_six_registered_profiles(client) -> None:
    test_client, _ = client
    payload = test_client.get("/v2/designs").json()

    assert payload["total"] == 6
    assert [item["design"] for item in payload["items"]] == list(DESIGNS)
    fifo = payload["items"][0]
    assert fifo["level"] == "L0"
    assert fifo["visible_tests"] == 7
    assert fifo["hidden_tests"] == 3
    # 阶段 5：服务器侧配置指纹与文件路径不再出现在公开视图里。
    for hidden in ("profile_digest", "spec_path", "golden_rtl", "reference_model", "visible_test"):
        assert hidden not in fifo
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


def _submit_two_runs(test_client: TestClient, manager: V2RunManager) -> tuple[str, str]:
    run_ids: list[str] = []
    for _ in range(2):
        response = test_client.post(
            "/v2/runs",
            json={"design": "fifo", "requirement": "设计一个 8 位同步 FIFO，深度 16"},
        )
        assert response.status_code == 202
        run_id = response.json()["run_id"]
        _await(manager, run_id)
        run_ids.append(run_id)
    return run_ids[0], run_ids[1]


def test_search_artifacts_spans_runs_with_metadata(client) -> None:
    test_client, manager = client
    first, second = _submit_two_runs(test_client, manager)

    page = test_client.get("/v2/artifacts").json()
    assert page["total"] == 2
    assert {item["run_id"] for item in page["items"]} == {first, second}
    assert page["scanned_runs"] == 2  # 每个 run 只有一份 RTL
    assert page["scanned_limit"] == 50
    assert page["truncated"] is False

    item = page["items"][0]
    assert item["design"] == "fifo"
    assert item["run_status"] == "PASSED"
    assert item["kind"] == "RTL"
    assert item["filename"] == "fifo.sv"
    assert item["submitted_at"].startswith("2")

    # 按名称 / checksum 子串检索（不区分大小写），下载仍走单 run 路由
    assert test_client.get("/v2/artifacts", params={"q": "rtl"}).json()["total"] == 2
    checksum = item["checksum"]
    by_checksum = test_client.get("/v2/artifacts", params={"q": checksum[-16:]})
    assert by_checksum.json()["total"] == 2
    assert test_client.get("/v2/artifacts", params={"q": "no-such-thing"}).json()[
        "total"
    ] == 0

    # kind 过滤与非法 kind（422，不静默退化成全量）
    assert test_client.get("/v2/artifacts", params={"kind": "SPEC"}).json()["total"] == 0
    assert test_client.get("/v2/artifacts", params={"kind": "RTL"}).json()["total"] == 2
    assert test_client.get("/v2/artifacts", params={"kind": "NOPE"}).status_code == 422


def test_search_artifacts_reports_truncation(client) -> None:
    test_client, manager = client
    _submit_two_runs(test_client, manager)

    limited = test_client.get("/v2/artifacts", params={"limit": 1}).json()
    assert len(limited["items"]) == 1
    assert limited["total"] == 2  # total 是扫描范围内的命中数，不是返回条数
    assert limited["truncated"] is True

    one_run = test_client.get("/v2/artifacts", params={"runs": 1}).json()
    assert one_run["total"] == 1
    assert one_run["scanned_runs"] == 1
    assert one_run["scanned_limit"] == 1
    assert one_run["truncated"] is True  # 还有更新的 run 没扫到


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


def test_minio_outage_keeps_metadata_routes_and_returns_503_for_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.v2.app.preflight_isolation", lambda **_: None)
    run_id = "v2-api-minio-down"
    local = ArtifactStore(tmp_path / "artifacts")
    report_ref = local.put_json(
        run_id=run_id,
        name="fifo_v2_report",
        payload={"run_id": run_id, "design": "fifo", "status": "BLOCKED"},
        filename="report.json",
    )
    records = MemoryRunStore()
    records.create(_record(run_id))
    records.mark_running(run_id, started_at=_now(), isolation={"mode": "test"})
    records.finish(
        run_id,
        status="BLOCKED",
        finished_at=_now(),
        report_ref=report_ref.model_dump(mode="json"),
        counts="visible: tests=7 failures=0 skipped=0",
    )
    remote = ArtifactStore(
        local.root,
        backend=_UnavailableBackend(),  # type: ignore[arg-type]
        index=_StaticIndex((report_ref,)),  # type: ignore[arg-type]
    )
    manager = V2RunManager(
        runner=lambda payload, run_id: V2RunOutcome(status="BLOCKED"),
        artifacts=remote,
        records=records,
        repo_root=ROOT,
    )
    app = create_v2_app(
        manager=manager, settings=ApiV2Settings(artifacts_root=local.root)
    )
    try:
        with TestClient(app) as test_client:
            listing = test_client.get("/v2/runs")
            assert listing.status_code == 200
            assert listing.json()["items"][0]["counts"] == (
                "visible: tests=7 failures=0 skipped=0"
            )
            assert test_client.get("/v2/runs/stats").status_code == 200
            assert test_client.get(f"/v2/runs/{run_id}/artifacts").status_code == 200
            assert test_client.get("/v2/artifacts").status_code == 200

            for path in (
                f"/v2/runs/{run_id}",
                f"/v2/runs/{run_id}/report",
                f"/v2/runs/{run_id}/export",
                f"/v2/runs/{run_id}/artifacts/fifo_v2_report",
            ):
                response = test_client.get(path)
                assert response.status_code == 503
                assert response.json()["code"] == "STORAGE_BACKEND_ERROR"
    finally:
        manager.close()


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


# --------------------------------------------------------------------------- 跨域


def test_cors_origins_are_parsed_and_deduplicated() -> None:
    settings = ApiV2Settings.from_env(
        {
            CORS_ORIGINS_ENV: (
                " http://localhost:5173 , https://ui.example.com , http://localhost:5173/ "
            )
        }
    )
    assert settings.cors_origins == ("http://localhost:5173", "https://ui.example.com")


def test_cors_defaults_to_disabled() -> None:
    assert ApiV2Settings.from_env({}).cors_origins == ()
    assert ApiV2Settings.from_env({CORS_ORIGINS_ENV: " , "}).cors_origins == ()


@pytest.mark.parametrize(
    "raw",
    [
        "*",
        "http://localhost:5173/app",
        "localhost:5173",
        "ftp://localhost",
        "http://localhost:5173?x=1",
        "http://user:pass@localhost:5173",
    ],
)
def test_cors_rejects_non_origin_entries(raw: str) -> None:
    with pytest.raises(ConfigurationError):
        ApiV2Settings.from_env({CORS_ORIGINS_ENV: raw})


def _cors_client(tmp_path: Path, *, origins: tuple[str, ...]) -> TestClient:
    manager = _manager(tmp_path, lambda payload, run_id: V2RunOutcome(status="PASSED"))
    app = create_v2_app(
        manager=manager,
        settings=ApiV2Settings(
            artifacts_root=tmp_path / "artifacts",
            cors_origins=origins,
        ),
    )
    return TestClient(app)


def test_cors_preflight_allows_configured_origin(tmp_path: Path) -> None:
    with _cors_client(tmp_path, origins=("http://localhost:5173",)) as test_client:
        response = test_client.options(
            "/v2/runs",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    allow_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allow_headers
    assert "content-type" in allow_headers
    assert response.headers["access-control-allow-methods"] == "GET, POST"


def test_cors_exposes_download_headers_on_actual_response(tmp_path: Path) -> None:
    with _cors_client(tmp_path, origins=("https://ui.example.com",)) as test_client:
        response = test_client.get(
            "/v2/designs", headers={"Origin": "https://ui.example.com"}
        )

    assert response.status_code == 200
    exposed = response.headers["access-control-expose-headers"].lower()
    assert "x-artifact-checksum" in exposed
    assert "x-artifact-version" in exposed
    assert "x-export-package" in exposed


def test_cors_rejects_unconfigured_origin(tmp_path: Path) -> None:
    with _cors_client(tmp_path, origins=("http://localhost:5173",)) as test_client:
        response = test_client.options(
            "/v2/runs",
            headers={
                "Origin": "http://evil.example",
                "Access-Control-Request-Method": "POST",
            },
        )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_cors_absent_when_not_configured(tmp_path: Path) -> None:
    with _cors_client(tmp_path, origins=()) as test_client:
        response = test_client.get(
            "/v2/designs", headers={"Origin": "http://localhost:5173"}
        )

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_health_reports_effective_cors_origins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.api.v2.app.probe_docker",
        lambda executor: DockerProbe(status=ToolStatus.NOT_INSTALLED, detail="测试替身"),
    )
    monkeypatch.delenv("EDA_ISOLATION", raising=False)
    monkeypatch.delenv("EDA_REQUIRE_DOCKER", raising=False)
    monkeypatch.setenv("EDA_ALLOW_UNSAFE_NONE", "1")

    with _cors_client(tmp_path, origins=("http://localhost:5173",)) as test_client:
        payload = test_client.get("/v2/health").json()

    assert payload["state"]["cors_origins"] == ["http://localhost:5173"]


# --------------------------------------------------------------------------- 续跑 HTTP


@pytest.fixture
def rerun_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """记录 worker 实际收到的请求，用来校验续跑载荷的继承规则。"""
    monkeypatch.setattr("app.api.v2.app.preflight_isolation", lambda **_: None)
    artifacts = ArtifactStore(tmp_path / "artifacts")
    seen: list[V2RunRequest] = []

    def runner(payload: V2RunRequest, run_id: str) -> V2RunOutcome:
        seen.append(payload)
        return V2RunOutcome(status="PASSED", history=(f"fake:{run_id}",))

    manager = V2RunManager(
        runner=runner,
        artifacts=artifacts,
        records=MemoryRunStore(),
        repo_root=ROOT,
    )
    app = create_v2_app(
        manager=manager,
        settings=ApiV2Settings(
            artifacts_root=tmp_path / "artifacts",
        ),
    )
    with TestClient(app) as test_client:
        yield test_client, manager, seen


def _submit_base(
    test_client: TestClient, manager: V2RunManager, *, llm_mode: str | None = None
) -> str:
    payload: dict[str, object] = {
        "design": "fifo",
        "requirement": "设计一个 8 位同步 FIFO，深度 16",
    }
    if llm_mode is not None:
        payload["llm_mode"] = llm_mode
    response = test_client.post("/v2/runs", json=payload)
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    _await(manager, run_id)
    return run_id


def test_rerun_unknown_run_returns_404(rerun_client) -> None:
    test_client, _, _ = rerun_client
    response = test_client.post("/v2/runs/v2-api-nope/rerun", json={"stage": "verify"})
    assert response.status_code == 404


def test_rerun_creates_a_new_run_inheriting_the_base_request(rerun_client) -> None:
    test_client, manager, seen = rerun_client
    base_id = _submit_base(test_client, manager, llm_mode="replay")

    response = test_client.post(f"/v2/runs/{base_id}/rerun", json={"stage": "verify"})

    assert response.status_code == 202
    body = response.json()
    assert body["run_id"] != base_id
    assert body["design"] == "fifo"
    _await(manager, body["run_id"])

    request = seen[-1]
    assert request.resume is not None
    assert (request.resume.base_run_id, request.resume.stage) == (base_id, "verify")
    assert request.rtl is None  # 省略即沿用 base 候选 RTL
    assert request.options is None  # 省略即继承 base 选项
    assert request.llm_mode == "replay"
    assert request.requirement.startswith("设计一个 8 位同步 FIFO")


def test_rerun_accepts_explicit_rtl_and_option_overrides(rerun_client) -> None:
    test_client, manager, seen = rerun_client
    base_id = _submit_base(test_client, manager)

    response = test_client.post(
        f"/v2/runs/{base_id}/rerun",
        json={
            "stage": "design",
            "rtl": {"kind": "inline", "text": "module fifo (); endmodule\n"},
            "options": {"max_debug_attempts": 1},
        },
    )

    assert response.status_code == 202
    _await(manager, response.json()["run_id"])
    request = seen[-1]
    assert isinstance(request.rtl, InlineRTLInput)
    assert request.options is not None and request.options.max_debug_attempts == 1


def test_rerun_rejects_free_stage_and_registered_rtl(rerun_client) -> None:
    test_client, manager, _ = rerun_client
    base_id = _submit_base(test_client, manager)

    free_stage = test_client.post(f"/v2/runs/{base_id}/rerun", json={"stage": "spec"})
    assert free_stage.status_code == 422
    assert free_stage.json()["code"] == "INVALID_REQUEST"

    registered = test_client.post(
        f"/v2/runs/{base_id}/rerun",
        json={"stage": "design", "rtl": {"kind": "registered"}},
    )
    assert registered.status_code == 422


def test_rerun_refuses_a_run_that_has_not_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.v2.app.preflight_isolation", lambda **_: None)
    gate = threading.Event()
    artifacts = ArtifactStore(tmp_path / "artifacts")

    def runner(payload: V2RunRequest, run_id: str) -> V2RunOutcome:
        gate.wait(timeout=10)
        return V2RunOutcome(status="PASSED", history=(f"fake:{run_id}",))

    manager = V2RunManager(
        runner=runner,
        artifacts=artifacts,
        records=MemoryRunStore(),
        repo_root=ROOT,
    )
    app = create_v2_app(
        manager=manager,
        settings=ApiV2Settings(
            artifacts_root=tmp_path / "artifacts",
        ),
    )
    with TestClient(app) as test_client:
        run_id = test_client.post(
            "/v2/runs",
            json={"design": "fifo", "requirement": "设计一个 8 位同步 FIFO，深度 16"},
        ).json()["run_id"]
        try:
            response = test_client.post(
                f"/v2/runs/{run_id}/rerun", json={"stage": "verify"}
            )
            assert response.status_code == 422
            assert "尚未结束" in response.json()["message"]
        finally:
            gate.set()  # 无论断言是否通过，都要放行 worker，避免 teardown 卡住
        _await(manager, run_id)

