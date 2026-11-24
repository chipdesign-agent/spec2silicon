"""公开视图映射层与关键接口的脱敏断言（阶段 5）。

两层验证：

1. **纯映射**——``app.security.public_view`` 的每个 ``public_*`` 只按白名单输出，
   内部字段（路径、端点、库名、桶名、引擎版本、引用校验和）不会漏出；
2. **端点**——真实装配 v2 应用（内存状态库 + 本地 Artifact），断言
   ``/v2/health``、``/v2/designs``、``/v2/runs``、``/v2/runs/{id}`` 的响应里
   没有 ``/mnt/``、``C:\\``、``examples/``、``app/``、``sha256``、``minio:``、
   ``mysql:``、``sqlite``、桶名与 Docker 版本号。

契约例外（已写入 ``docs/security.md``）：``/v2/runs/{id}/report`` 与
``/v2/runs/{id}/artifacts`` 保留 ``sha256:...`` 内容摘要——它们是运行证据的身份；
因此详情的 ``sha256`` 断言跳过 ``report`` 子树，其余字段一律不得出现摘要。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.v2.app import ApiV2Settings, create_v2_app
from app.api.v2.service import V2RunManager, V2RunOutcome
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, ToolStatus
from app.models.run_record import RunRecord
from app.persistence.artifact_index import MySQLSettings
from app.runtime.isolation import DockerProbe
from app.runtime.workspace import repository_root
from app.security.public_view import (
    public_artifact,
    public_design,
    public_environment,
    public_errors,
    public_history,
    public_isolation,
    public_report,
    public_state,
    public_storage_health,
)
from app.storage.artifact_store import ArtifactStore
from app.storage.factory import StorageSettings
from app.storage.minio_backend import MinioSettings
from tests.support.memory_run_store import MemoryRunStore

ROOT = repository_root()
RUN_ID = "run-20260101T000000Z-0123456789abcdef0123456789abcdef"
LEGACY_RUN_ID = "run-20260101T000001Z-0123456789abcdef0123456789abcdef"
DIGEST = "sha256:" + "a" * 64
BUCKET = "cda-artifacts-test"

#: 关键接口一律不得出现的内部信息（用户要求的脱敏清单，去掉 ``sha256`` 后
#: 也用于 ``report`` 子树的断言——报告正文保留内容摘要作为证据身份）。
FORBIDDEN = (
    "/mnt/",
    "C:\\",
    "examples/",
    "app/",
    "minio:",
    "mysql:",
    "sqlite",
    BUCKET,
    "Server Version",
)


def _assert_no_internal_leak(text: str) -> None:
    for token in FORBIDDEN:
        assert token not in text, f"响应泄漏内部信息：{token}"


# --------------------------------------------------------------------------- 纯映射


def test_public_artifact_never_exposes_uri_or_checksum() -> None:
    ref = ArtifactRef(
        run_id=RUN_ID,
        name="report",
        version=2,
        filename="report.json",
        checksum=DIGEST,
        size_bytes=1024,
        media_type="application/json",
        kind=ArtifactKind.REPORT,
    )
    payload = public_artifact(ref)
    assert payload == {
        "name": "report",
        "version": 2,
        "filename": "report.json",
        "size_bytes": 1024,
        "media_type": "application/json",
        "kind": ArtifactKind.REPORT.value,
    }
    assert "uri" not in payload and "checksum" not in payload


def test_public_isolation_drops_mounts_and_engine_fingerprint() -> None:
    plan = {
        "requested": "docker",
        "effective": "docker",
        "reason": f"镜像就绪，工作区 {ROOT / 'scratch'}",
        "unsafe": False,
        "image": "cda-eda:test",
        "limits": {"cpus": 1.0, "memory": "2048m", "pids_limit": 256},
        "resources": {
            "profile": "small",
            "memory_mib": 2048,
            "timeout_s": 600,
            "clamped_by": ["global_limit"],
        },
        "mounts": {
            "root": "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent",
            "read_only": True,
            "writable": ["/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/examples/fifo/out"],
        },
        "docker": {
            "status": "OK",
            "detail": "Server Version 24.0.7",
            "server_version": "24.0.7",
        },
    }
    projected = public_isolation(plan)
    assert projected["sandboxed"] is True
    assert projected["location"] == "builtin-sandbox"
    assert projected["docker"] == {"status": "OK"}
    assert "mounts" not in projected
    assert projected["resources"]["profile"] == "small"
    assert projected["resources"]["clamped_by"] == ["global_limit"]
    _assert_no_internal_leak(json.dumps(projected, ensure_ascii=False))


def test_public_isolation_marks_host_restricted_runs() -> None:
    projected = public_isolation({"effective": "none", "reason": "docker 不可用", "unsafe": True})
    assert projected["sandboxed"] is False
    assert projected["location"] == "host-restricted"
    assert projected["unsafe"] is True


def test_public_environment_keeps_only_whitelisted_keys() -> None:
    payload = {
        "resource_profile": "custom",
        "cpus": 1.5,
        "memory_mib": 3072,
        "pids_limit": 1024,
        "timeout_s": 120,
        "clamped_by": ["global_limit", "hard_limit"],
        "simulator": "verilator",
        "simulator_version": "5.020",
        "image": "cda-eda:test",
        "image_tag": "test",
        "location": "builtin-sandbox",
        "endpoint": "minio:9000",
        "database": "cda_main",
        "mysql_password": "pw",
        "local_root": "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts",
    }
    projected = public_environment(payload)
    assert projected is not None
    assert set(projected) == {
        "resource_profile",
        "cpus",
        "memory_mib",
        "pids_limit",
        "timeout_s",
        "clamped_by",
        "simulator",
        "simulator_version",
        "image",
        "image_tag",
        "location",
    }
    assert projected["clamped_by"] == ["global_limit", "hard_limit"]
    _assert_no_internal_leak(json.dumps(projected, ensure_ascii=False))


@pytest.mark.parametrize("payload", [{}, None, {"unknown": 1}])
def test_public_environment_is_none_when_nothing_is_recorded(payload) -> None:
    assert public_environment(payload) is None


def test_public_report_drops_internal_refs_but_keeps_evidence_digest() -> None:
    report = {
        "run_id": RUN_ID,
        "design": "fifo",
        "spec_path": f"{ROOT}/examples/fifo/spec.md",
        "request": {"design": "fifo", "rtl": {"text": "module fifo; endmodule"}},
        "environment": {"image": "cda-eda:test", "dsn": "mysql://cda:pw@mysql:3306/cda_test"},
        "dependency_manifest": {
            "run_id": RUN_ID,
            "name": "deps",
            "version": 1,
            "checksum": DIGEST,
            "uri": f"minio://{BUCKET}/deps.json",
        },
        "rtl_bundle": {"digest": DIGEST, "modules": [{"path": f"{ROOT}/examples/fifo/rtl/fifo.v"}]},
        "verification_identity": {"verification_digest": DIGEST, "source": {"uri": f"minio://{BUCKET}/x"}},
        "notes": f"日志在 {ROOT}/scratch/run-x/results.xml，桶 {BUCKET}，Server Version: 24.0.7",
    }
    projected = public_report(report)
    assert projected is not None
    assert "dependency_manifest" not in projected
    assert "request" not in projected
    assert "environment" not in projected
    assert "spec_path" not in projected
    assert "source" not in projected["verification_identity"]
    assert projected["verification_identity"]["verification_digest"] == DIGEST
    assert projected["rtl_bundle"]["digest"] == DIGEST  # 内容摘要保留，路径清掉
    _assert_no_internal_leak(json.dumps(projected, ensure_ascii=False))
    assert "<path>" in projected["notes"]


def test_public_report_degrades_artifact_ref_shapes() -> None:
    report = {
        "run_id": RUN_ID,
        "stages": [
            {
                "stage": "visible",
                "artifacts": [
                    {
                        "run_id": RUN_ID,
                        "name": "results",
                        "version": 1,
                        "checksum": DIGEST,
                        "uri": "artifact://run/results/v1/results.xml",
                        "filename": "results.xml",
                    }
                ],
            }
        ],
    }
    projected = public_report(report)
    assert projected is not None
    assert projected["stages"][0]["artifacts"] == [
        {"name": "results", "version": 1, "kind": None}
    ]


def test_public_errors_and_history_are_redacted() -> None:
    errors = [
        {
            "code": "STORAGE_BACKEND_ERROR",
            "message": f"读取 {ROOT}/artifacts 失败：mysql://cda:pw@mysql:3306/cda_test",
            "context": {"detail": "sqlite fallback", "local_root": f"{ROOT}/artifacts"},
        }
    ]
    projected = public_errors(errors)
    assert projected[0]["code"] == "STORAGE_BACKEND_ERROR"
    _assert_no_internal_leak(json.dumps(projected, ensure_ascii=False))
    assert "<dsn>" in projected[0]["message"]

    history = public_history([f"结果在 {ROOT}/scratch/run-1", f"摘要 {DIGEST}"])
    _assert_no_internal_leak(json.dumps(history, ensure_ascii=False))
    assert "<digest>" in history[1]


def test_public_state_drops_database_name() -> None:
    state = public_state(
        {
            "backend": "mysql",
            "schema_version": 1,
            "profile": "test",
            "database": "cda_test",
            "host": "mysql",
            "port": 3306,
        },
        schema_version=1,
        cors_origins=(),
    )
    assert state["backend"] == "mysql"
    assert state["profile"] == "test"
    assert "database" not in state and "host" not in state and "port" not in state


def test_public_storage_health_keeps_only_verdicts() -> None:
    raw = {
        "backend": "minio+mysql",
        "configured": True,
        "local_root": f"{ROOT}/artifacts",
        "index": "mysql",
        "byte_authority": "minio",
        "meta_authority": "mysql",
        "local_role": "cache",
        "minio": {
            "backend": "minio",
            "endpoint": "minio:9000",
            "bucket": BUCKET,
            "secure": False,
            "available": True,
            "access_key_set": True,
        },
        "mysql": {
            "backend": "mysql",
            "host": "mysql",
            "port": 3306,
            "database": "cda_test",
            "available": True,
            "table_exists": True,
        },
        "probe_error": "connection refused",
    }
    projected = public_storage_health(raw)
    assert projected == {
        "mode": "remote",
        "backend": "minio+mysql",
        "byte_authority": "minio",
        "meta_authority": "mysql",
        "local_role": "cache",
        "probe_ok": False,
        "minio": {"available": True, "secure": False},
        "mysql": {"available": True, "table_exists": True},
    }
    _assert_no_internal_leak(json.dumps(projected, ensure_ascii=False))


def test_public_design_hides_paths_and_engine_manifests() -> None:
    profile = SimpleNamespace(
        design="fifo",
        top="fifo",
        level="L2",
        ports=[SimpleNamespace(name="clk", direction="input", width=1)],
        parameters=[SimpleNamespace(name="DEPTH", value="16")],
        clocks=[
            SimpleNamespace(
                name="clk",
                clock="clk",
                edge="posedge",
                reset="rst",
                reset_active="high",
                reset_timing="sync",
            )
        ],
        visible=SimpleNamespace(module="fifo_visible", visibility="visible", expected_tests=7),
        hidden=SimpleNamespace(module="fifo_hidden", visibility="hidden", expected_tests=3),
        formal_tasks=(
            SimpleNamespace(
                name="fifo_prove",
                mode="prove",
                depth=12,
                manifest=f"{ROOT}/examples/fifo/formal/fifo.sby",
            ),
        ),
        additional_suites=(
            SimpleNamespace(module="fifo_extra", visibility="visible", expected_tests=2),
        ),
        verification_package="enhanced-v1",
        scene_manifest=f"{ROOT}/examples/fifo/scenes.json",
        spec_path=f"{ROOT}/examples/fifo/spec.md",
        golden_rtl=f"{ROOT}/examples/fifo/golden/fifo.v",
        reference_model=f"{ROOT}/examples/fifo/ref/model.py",
    )
    projected = public_design(profile)
    assert projected["formal_tasks"] == [{"name": "fifo_prove", "mode": "prove", "depth": 12}]
    assert projected["hidden_suite_present"] is True
    assert projected["scene_matrix_present"] is True
    assert [suite["module"] for suite in projected["visible_suites"]] == [
        "fifo_visible",
        "fifo_extra",
    ]
    for key in ("spec_path", "golden_rtl", "reference_model", "scene_manifest", "manifest"):
        assert key not in projected
    assert "manifest" not in projected["formal_tasks"][0]
    _assert_no_internal_leak(json.dumps(projected, ensure_ascii=False))


# --------------------------------------------------------------------------- 端点


def _isolation() -> dict:
    """模拟 runner 写入的 ``isolation_json``：含真实挂载与引擎版本。"""

    return {
        "requested": "docker",
        "effective": "docker",
        "reason": f"仓库根 {ROOT} 只读挂载",
        "unsafe": False,
        "image": "cda-eda:test",
        "limits": {"cpus": 1.0, "memory": "2048m", "pids_limit": 256},
        "resources": {
            "profile": "custom",
            "memory_mib": 3072,
            "timeout_s": 120,
            "clamped_by": ["global_limit"],
        },
        "mounts": {
            "root": str(ROOT),
            "read_only": True,
            "writable": [str(ROOT / "examples" / "fifo" / "out")],
        },
        "docker": {"status": "OK", "detail": "Server Version 24.0.7", "server_version": "24.0.7"},
    }


def _environment() -> dict:
    return {
        "resource_profile": "custom",
        "cpus": 1.5,
        "memory_mib": 3072,
        "pids_limit": 1024,
        "timeout_s": 120,
        "clamped_by": ["global_limit"],
        "simulator": "verilator",
        "simulator_version": "5.020",
        "image": "cda-eda:test",
        "image_tag": "test",
        "location": "builtin-sandbox",
        # 内部字段：runner 不写这些键，这里显式注入以证明视图按白名单收敛
        "database": "cda_main",
        "endpoint": "minio:9000",
    }


def _report() -> dict:
    return {
        "run_id": RUN_ID,
        "design": "fifo",
        "status": "PASSED",
        "spec_path": f"{ROOT}/examples/fifo/spec.md",
        "request": {"design": "fifo", "rtl": {"text": "module fifo; endmodule"}},
        "dependency_manifest": {
            "run_id": RUN_ID,
            "name": "deps",
            "version": 1,
            "checksum": DIGEST,
            "uri": f"minio://{BUCKET}/deps.json",
        },
        "rtl_bundle": {"digest": DIGEST, "modules": "invalid-shape"},  # 触发早退，不读 Artifact
        "environment": {"image": "cda-eda:test"},
        "stages": [
            {
                "stage": "visible",
                "attempt": 1,
                "simulation": {
                    "tests": 7,
                    "failures": 0,
                    "skipped": 0,
                    "log_path": f"{ROOT}/scratch/run-x/results.xml",
                },
            }
        ],
        "notes": f"桶 {BUCKET}，库 mysql://cda:pw@mysql:3306/cda_test，sqlite 备用",
    }


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "app.api.v2.app.probe_docker",
        lambda executor: DockerProbe(
            status=ToolStatus.OK, detail="Server Version 24.0.7", client_version="24.0.7"
        ),
    )
    monkeypatch.setenv("EDA_ISOLATION", "docker")
    monkeypatch.setenv("EDA_DOCKER_IMAGE", "cda-eda:test")
    monkeypatch.setenv("EDA_REQUIRE_DOCKER", "1")

    artifacts = ArtifactStore(tmp_path / "artifacts")
    records = MemoryRunStore()
    manager = V2RunManager(
        runner=lambda payload, run_id: V2RunOutcome(status="PASSED"),
        artifacts=artifacts,
        records=records,
        repo_root=ROOT,
    )
    report_ref = artifacts.put_json(
        run_id=RUN_ID, name="report", payload=_report(), kind=ArtifactKind.REPORT
    )

    submitted = datetime.now(UTC)

    records.create(
        RunRecord(
            run_id=RUN_ID,
            design="fifo",
            status="PENDING",
            request={"design": "fifo", "requirement": "设计一个 8 位同步 FIFO"},
            submitted_at=submitted,
        )
    )
    records.mark_running(
        RUN_ID, started_at=submitted, isolation=_isolation(), environment=_environment()
    )
    records.finish(
        RUN_ID,
        status="PASSED",
        finished_at=submitted,
        report_ref=report_ref.model_dump(mode="json"),
        counts="visible: tests=7 failures=0 skipped=0",
        errors=(
            {
                "code": "NOTE",
                "message": f"日志在 {ROOT}/scratch/run-x/results.xml（mysql://cda:pw@mysql:3306/cda_test）",
                "context": {"local_root": str(ROOT / "artifacts")},
            },
        ),
        history=(f"结果在 {ROOT}/scratch/run-x", f"摘要 {DIGEST}"),
    )
    # 旧记录：没有 environment 列，也没有报告
    records.create(
        RunRecord(
            run_id=LEGACY_RUN_ID,
            design="fifo",
            status="PENDING",
            request={"design": "fifo", "requirement": "历史运行"},
            submitted_at=submitted,
        )
    )
    records.mark_running(LEGACY_RUN_ID, started_at=submitted, isolation={})
    records.finish(LEGACY_RUN_ID, status="FAILED", finished_at=submitted, counts=None)

    settings = ApiV2Settings(
        artifacts_root=tmp_path / "artifacts",
        storage=StorageSettings(
            backend="minio+mysql",
            minio=MinioSettings(
                endpoint="minio:9000",
                access_key="access",
                secret_key="secret",
                bucket=BUCKET,
            ),
            mysql=MySQLSettings(
                host="mysql",
                user="cda",
                password="pw",
                database="cda_test",
            ),
        ),
    )
    app = create_v2_app(manager=manager, settings=settings)
    with TestClient(app) as test_client:
        yield test_client


def test_health_never_exposes_locations_endpoints_or_engine_version(client) -> None:
    response = client.get("/v2/health")
    assert response.status_code == 200
    _assert_no_internal_leak(response.text)
    payload = response.json()

    assert payload["isolation"]["location"] == "builtin-sandbox"
    assert payload["isolation"]["docker"] == {"status": "OK"}
    assert "mounts" not in payload["isolation"]

    state = payload["state"]
    assert "database" not in state and "host" not in state
    assert state["backend"] == "memory"  # 内存状态库自报后端，不冒充 MySQL

    storage = payload["storage"]
    assert storage["mode"] == "remote"
    assert storage["minio"] == {"available": False, "secure": False}
    assert storage["mysql"] == {"available": False, "table_exists": False}
    for key in ("endpoint", "bucket", "host", "port", "database", "local_root"):
        assert key not in json.dumps(storage)


def test_designs_never_expose_registration_paths(client) -> None:
    response = client.get("/v2/designs")
    assert response.status_code == 200
    _assert_no_internal_leak(response.text)
    items = response.json()["items"]
    assert items, "至少应返回一个已登记设计"
    for item in items:
        for key in ("spec_path", "golden_rtl", "reference_model", "path", "root", "manifest"):
            assert key not in json.dumps(item)


def test_run_list_only_carries_actual_recorded_environment(client) -> None:
    response = client.get("/v2/runs")
    assert response.status_code == 200
    _assert_no_internal_leak(response.text)
    items = {item["run_id"]: item for item in response.json()["items"]}

    current = items[RUN_ID]
    assert current["environment"]["resource_profile"] == "custom"
    assert current["environment"]["cpus"] == 1.5
    assert "database" not in current["environment"]
    assert "endpoint" not in current["environment"]

    # 旧记录没有 environment：不拿当前全局档位冒充
    assert items[LEGACY_RUN_ID]["environment"] is None


def test_run_detail_redacts_everything_but_report_digests(client) -> None:
    response = client.get(f"/v2/runs/{RUN_ID}")
    assert response.status_code == 200
    _assert_no_internal_leak(response.text)
    payload = response.json()

    assert payload["environment"]["timeout_s"] == 120
    assert payload["environment"]["simulator"] == "verilator"
    assert payload["environment"]["simulator_version"] == "5.020"
    assert payload["environment"]["image_tag"] == "test"
    assert payload["environment"]["location"] == "builtin-sandbox"
    assert payload["artifacts"]  # 摘要列表仍在，但不带 checksum
    for artifact in payload["artifacts"]:
        assert "checksum" not in artifact and "uri" not in artifact
    assert "checksum" not in payload["report_artifact"]

    # 除 report 子树外，任何字段都不得出现 sha256 摘要
    body = dict(payload)
    report = body.pop("report")
    assert "sha256" not in json.dumps(body, ensure_ascii=False)
    # report 子树保留内容摘要（证据身份），但位置类信息仍被清掉
    assert DIGEST in report["rtl_bundle"]["digest"]
    _assert_no_internal_leak(json.dumps(report, ensure_ascii=False))
    assert "dependency_manifest" not in report
    assert "spec_path" not in report

    legacy = client.get(f"/v2/runs/{LEGACY_RUN_ID}").json()
    assert legacy["environment"] is None
    assert legacy["report"] is None


def test_capabilities_has_no_engine_manifest_or_paths(client) -> None:
    response = client.get("/v2/capabilities")
    assert response.status_code == 200
    _assert_no_internal_leak(response.text)
    for profile in response.json()["profiles"]:
        for task in profile["formal_tasks"]:
            assert set(task) == {"name", "mode", "depth"}
