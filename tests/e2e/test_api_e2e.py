"""Phase 6 端到端：通过 HTTP 触发**真实** Verilator 仿真并下载证据。

红线 1：本文件不采信 ``status=PASSED`` 字面量，必须同时核对
``results.xml`` 的 tests/failures 计数与下载内容的 checksum。
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.app import ApiSettings, create_app
from app.api.service import RunManager
from app.api.workers import build_runner
from app.runtime.env import EDA_PREFIX_ENV, eda_bin
from app.runtime.process import PASSTHROUGH_ENV
from app.storage.artifact_store import ArtifactStore

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"
EDA_ENV = Path(os.environ.get(EDA_PREFIX_ENV, str(eda_bin().parent)))
EXPECTED_TESTS = 7
SEED = 20261112


def _verilator_path() -> Path | None:
    candidate = EDA_ENV / "bin" / "verilator"
    if candidate.is_file():
        return candidate
    found = shutil.which("verilator")
    return Path(found) if found else None


pytestmark = [
    pytest.mark.integration,
    pytest.mark.requires_verilator,
    pytest.mark.skipif(
        _verilator_path() is None,
        reason=f"未找到真实 Verilator（期望 {EDA_ENV / 'bin' / 'verilator'}）",
    ),
]

#: 只透传进程需要的变量：显式不含 EDA_ISOLATION，保证本用例走本机受限执行。
#: ``EDA_ALLOW_UNSAFE_NONE=1`` 是本机开发流程的**显式**降级开关：默认 fail-closed，
#: 不设它 API 提交会被 503 拒绝（见 ``tests/integration/test_api_fail_closed.py``）。
BASE_ENV = {
    key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ
} | {"EDA_ALLOW_UNSAFE_NONE": "1"}


@pytest.fixture(autouse=True)
def _explicit_local_dev_degradation(monkeypatch: pytest.MonkeyPatch) -> None:
    """API 的提交前 fail-closed 预检读 ``os.environ``，本文件显式声明“允许无隔离运行”。"""
    monkeypatch.setenv("EDA_ALLOW_UNSAFE_NONE", "1")
    monkeypatch.delenv("EDA_ISOLATION", raising=False)


BODY = {
    "requirement": (
        "设计一个同步 FIFO：DATA_WIDTH=8，DEPTH=16；同步高有效复位；"
        "dout 为寄存器输出（非 FWFT）；满时写被忽略、空时读被忽略。"
    ),
    "spec": "spec.yaml",
    "rtl": "rtl/fifo.sv",
    "expected_tests": EXPECTED_TESTS,
    "seed": SEED,
    "max_retries": 0,
}


def _wait_http(client: TestClient, run_id: str, *, timeout: float = 900.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/runs/{run_id}")
        assert response.status_code == 200, response.text
        body = response.json()
        if body["status"] not in ("PENDING", "RUNNING"):
            return body
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} 在 {timeout}s 内未收口")


def _client(tmp_path: Path) -> tuple[TestClient, RunManager]:
    store = ArtifactStore(tmp_path / "artifacts")
    manager = RunManager(
        runner=build_runner(
            store=store, example_dir=EXAMPLE_DIR, repo_root=REPO_ROOT, env=BASE_ENV
        ),
        store=store,
        example_dir=EXAMPLE_DIR,
        workers=1,
    )
    app = create_app(
        manager=manager,
        settings=ApiSettings(example_dir=EXAMPLE_DIR, artifacts_root=store.root),
    )
    return TestClient(app), manager


def test_api_submit_passes_with_real_results_xml(tmp_path: Path) -> None:
    client, manager = _client(tmp_path)
    try:
        with client:
            created = client.post("/runs", json=BODY)
            assert created.status_code == 202, created.text
            run_id = created.json()["run_id"]

            detail = _wait_http(client, run_id)
            assert detail["status"] == "PASSED", detail["history"]
            counts = detail["report"]["simulation"]["counts"]
            assert counts["tests"] == EXPECTED_TESTS
            assert counts["failures"] == 0
            # 隔离状态必须如实（本机没有 daemon → none），不允许含糊
            assert detail["isolation"]["effective"] in {"none", "docker"}
            assert detail["isolation"]["requested"] in {"none", "docker"}
            if detail["isolation"]["effective"] == "none":
                # 显式降级必须被标记：本机开发流程不允许“无隔离但看起来安全”
                assert detail["isolation"]["unsafe"] is True

            artifacts = client.get(f"/runs/{run_id}/artifacts").json()["items"]
            results = [item for item in artifacts if item["filename"] == "results.xml"]
            assert results, "缺少 results.xml 工件"
            download = client.get(f"/runs/{run_id}/artifacts/{results[0]['name']}")
            assert download.status_code == 200
            assert download.headers["x-artifact-checksum"] == results[0]["checksum"]
            assert b"<testsuite" in download.content
    finally:
        manager.close()


def test_api_reports_failed_bug_rtl_as_failed(tmp_path: Path) -> None:
    client, manager = _client(tmp_path)
    try:
        with client:
            payload = {**BODY, "rtl": "bugs/bug_write_when_full.sv", "max_retries": 0}
            created = client.post("/runs", json=payload)
            assert created.status_code == 202, created.text
            run_id = created.json()["run_id"]

            detail = _wait_http(client, run_id)
            assert detail["status"] == "FAILED", detail["history"]
            counts = detail["report"]["simulation"]["counts"]
            assert counts["failures"] > 0
            assert detail["failure_kind"] in {"SIMULATION_MISMATCH", None}
            # 失败时不得出现 report（PASSED 判定）以外的"成功"字样
            assert detail["report"]["status"] == "FAILED"
    finally:
        manager.close()
