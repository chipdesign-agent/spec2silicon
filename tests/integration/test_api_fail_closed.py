"""Phase 6.6 集成测试：默认 fail-closed（不可信输入必须有隔离）。

断言的是**拒绝**而不是降级：

* 不设 ``EDA_ALLOW_UNSAFE_NONE`` 时，``POST /runs`` 直接 503 + ``ISOLATION_UNAVAILABLE``，
  ``context.reason`` 说明为什么没有隔离，runner 根本不会被调用；
* 显式设 ``EDA_ALLOW_UNSAFE_NONE=1`` 后才允许运行，且 ``isolation.unsafe=true``，
  不允许“无隔离但看起来安全”；
* ``/health`` 在开关打开时同样标注 ``unsafe=true``。

本文件不需要 Docker daemon：要验证的正是 daemon 不可用时（或请求 none 时）的行为。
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
from app.models.enums import RunStatus
from app.runtime.isolation import resolve_sandbox
from app.storage.artifact_store import ArtifactStore

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"

ALLOW_UNSAFE_ENV = "EDA_ALLOW_UNSAFE_NONE"

pytestmark = pytest.mark.integration

BODY = {
    "requirement": "设计一个同步 FIFO：DATA_WIDTH=8，DEPTH=16，同步高有效复位",
    "spec": "spec.yaml",
    "rtl": "rtl/fifo.sv",
}


def _recording_runner(calls: list[str]):
    """仿真执行是桩（不跑真实 EDA），但隔离决策是真函数 ``resolve_sandbox``。"""

    def runner(request, run_id: str) -> RunOutcome:
        calls.append(run_id)
        plan = resolve_sandbox(None, requested=request.isolation, untrusted=True)
        return RunOutcome(
            status=RunStatus.PASSED,
            report=None,
            history=("stub: 通过",),
            isolation=plan.describe(),
        )

    return runner


@contextmanager
def _api(store: ArtifactStore, *, calls: list[str]) -> Iterator[TestClient]:
    manager = RunManager(
        runner=_recording_runner(calls), store=store, example_dir=EXAMPLE_DIR
    )
    app = create_app(
        manager=manager,
        settings=ApiSettings(example_dir=EXAMPLE_DIR, artifacts_root=store.root),
    )
    try:
        with TestClient(app) as client:
            yield client
    finally:
        manager.close()


def _wait(client: TestClient, run_id: str, *, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = client.get(f"/runs/{run_id}").json()
        if body["status"] not in ("PENDING", "RUNNING"):
            return body
        time.sleep(0.01)
    raise AssertionError(f"run {run_id} 未在 {timeout}s 内收口")


@pytest.fixture()
def clean_isolation_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """清掉隔离相关变量：本文件自己决定每一项的取值。"""
    for key in (
        "EDA_ISOLATION",
        "EDA_DOCKER_IMAGE",
        ALLOW_UNSAFE_ENV,
        "EDA_REQUIRE_DOCKER",
    ):
        monkeypatch.delenv(key, raising=False)


def test_submit_is_rejected_without_explicit_unsafe_switch(
    tmp_path: Path, clean_isolation_env: None
) -> None:
    """未开开关 + 请求 none → 提交即拒绝，runner 不运行。"""
    calls: list[str] = []
    with _api(ArtifactStore(tmp_path / "artifacts"), calls=calls) as client:
        response = client.post("/runs", json=BODY)

    assert response.status_code == 503, response.text
    body = response.json()
    assert body["code"] == "ISOLATION_UNAVAILABLE"
    context = body.get("context", {})
    assert context.get("reason"), "拒绝必须说明原因（reason 不得为空）"
    assert ALLOW_UNSAFE_ENV in context.get("hint", ""), "必须指出显式开关的名字"
    assert calls == [], "被拒绝的提交不得进入执行"


def test_submit_is_rejected_when_docker_requested_but_image_missing(
    tmp_path: Path, clean_isolation_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """请求 docker 但镜像未配置 → 同样拒绝（不静默降级）。"""
    monkeypatch.setenv("EDA_ISOLATION", "docker")
    calls: list[str] = []
    with _api(ArtifactStore(tmp_path / "artifacts"), calls=calls) as client:
        response = client.post("/runs", json=BODY)

    assert response.status_code == 503, response.text
    body = response.json()
    assert body["code"] == "ISOLATION_UNAVAILABLE"
    assert "EDA_DOCKER_IMAGE" in body["context"]["reason"]
    assert calls == []


def test_submit_allowed_with_explicit_switch_and_marked_unsafe(
    tmp_path: Path, clean_isolation_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """显式开关后才允许运行，且运行记录必须标注 unsafe=true。"""
    monkeypatch.setenv(ALLOW_UNSAFE_ENV, "1")
    calls: list[str] = []
    with _api(ArtifactStore(tmp_path / "artifacts"), calls=calls) as client:
        created = client.post("/runs", json=BODY)
        assert created.status_code == 202, created.text
        detail = _wait(client, created.json()["run_id"])

    assert calls, "显式开关下应当真的执行"
    assert detail["isolation"]["effective"] == "none"
    assert detail["isolation"]["unsafe"] is True


def test_health_marks_unsafe_only_when_switch_is_on(
    tmp_path: Path, clean_isolation_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``/health`` 必须让外部看见“当前配置允许无隔离运行”。"""
    calls: list[str] = []
    with _api(ArtifactStore(tmp_path / "artifacts"), calls=calls) as client:
        off = client.get("/health").json()
        monkeypatch.setenv(ALLOW_UNSAFE_ENV, "1")
        on = client.get("/health").json()

    assert off["isolation"]["effective"] == "none"
    assert off["isolation"]["unsafe"] is False
    assert on["isolation"]["unsafe"] is True
