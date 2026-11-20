"""Phase 6.7 集成测试：worker 侧 fail-closed（预检通过后 daemon 掉线）。

场景：``POST /runs`` 的预检拿到 ``docker info`` OK，任务入队；worker 真正开跑前会**再探一次**。
如果这一次探不到 daemon，不可信输入必须**拒绝执行**：

* 状态 ``FAILED``、原因码 ``ISOLATION_UNAVAILABLE``、带 ``reason``；
* 一个子进程都不启动（``ProcessExecutor.run`` 从未被调用）；
* 只有 ``EDA_ALLOW_UNSAFE_NONE=1`` 才放行，且 ``isolation.unsafe=true``。

注入点只控制“探到什么”（``probe_factory``），**决策逻辑仍走真实** ``resolve_sandbox``。
本文件不需要 Docker daemon：要验证的正是 daemon 不在时的行为。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.api import workers as workers_module
from app.api.schemas import RunRequest
from app.api.workers import build_runner
from app.graph.main import WorkflowResult
from app.models.enums import IsolationMode, RunStatus, ToolStatus
from app.runtime.isolation import DockerProbe, resolve_sandbox
from app.storage.artifact_store import ArtifactStore

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"

ALLOW_UNSAFE_ENV = "EDA_ALLOW_UNSAFE_NONE"

pytestmark = pytest.mark.integration

REQUEST = RunRequest(
    requirement="设计一个同步 FIFO：DATA_WIDTH=8，DEPTH=16，同步高有效复位",
    spec="spec.yaml",
    rtl="rtl/fifo.sv",
    isolation=IsolationMode.DOCKER,
)


def _probe_ok(_executor=None) -> DockerProbe:
    return DockerProbe(
        status=ToolStatus.OK, detail="Server Version 28.3.2", client_version="28.3.2"
    )


def _probe_down(_executor=None) -> DockerProbe:
    return DockerProbe(
        status=ToolStatus.ERROR,
        detail="Cannot connect to the Docker daemon at unix:///var/run/docker.sock",
    )


@pytest.fixture()
def isolation_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """显式给出一份隔离环境：请求 docker 且镜像已配置（预检这一侧的配置）。"""
    for key in ("EDA_ALLOW_UNSAFE_NONE", "EDA_REQUIRE_DOCKER"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("EDA_ISOLATION", "docker")
    monkeypatch.setenv("EDA_DOCKER_IMAGE", "cda-eda:6.7")
    return dict(os.environ)


def test_precheck_passes_but_worker_refuses_when_daemon_is_gone(
    tmp_path: Path, isolation_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """预检 OK → worker 复探失败：FAILED + ISOLATION_UNAVAILABLE，且没有启动任何进程。"""
    # 1) 预检这一侧：真实 resolve_sandbox + OK 探测 → 计划是 docker
    precheck = resolve_sandbox(
        None,
        requested=IsolationMode.DOCKER,
        env=isolation_env,
        untrusted=True,
        probe=_probe_ok(),
    )
    assert precheck.sandboxed, "预检本应通过（这里用注入的 OK 探测模拟）"

    # 2) worker 这一侧：同一份决策逻辑，但探测结果是“掉线”
    spawned: list[object] = []

    def _no_process(self, *args, **kwargs):  # noqa: ANN001, ARG001
        spawned.append(args)
        raise AssertionError("worker 拒绝时不得启动任何子进程")

    monkeypatch.setattr(
        "app.runtime.process.ProcessExecutor.run", _no_process, raising=True
    )

    runner = build_runner(
        store=ArtifactStore(tmp_path / "artifacts"),
        example_dir=EXAMPLE_DIR,
        repo_root=REPO_ROOT,
        env=isolation_env,
        probe_factory=_probe_down,
    )
    outcome = runner(REQUEST, "api-p67-worker-down")

    assert spawned == [], "拒绝路径不得创建任何子进程"
    assert outcome.status is RunStatus.FAILED, outcome
    codes = [item["code"] for item in outcome.errors]
    assert "ISOLATION_UNAVAILABLE" in codes, outcome.errors
    reason = outcome.errors[0]["context"]["reason"]
    assert "daemon" in reason
    assert outcome.isolation["effective"] == "none"
    assert outcome.isolation["unsafe"] is False
    assert outcome.isolation["requested"] == "docker"
    assert "复探隔离失败" in outcome.history[0]


def test_worker_allows_degraded_run_only_with_explicit_switch(
    tmp_path: Path, isolation_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """开关打开后才放行；放行时 ``unsafe=true``，且 reason 里写明是无隔离运行。"""
    env = dict(isolation_env)
    env[ALLOW_UNSAFE_ENV] = "1"

    # 只把“工作流本体”打桩（要测的是隔离闸门），隔离决策仍是真实函数
    def _stub_workflow(deps, requirement, *, run_id, **kwargs):  # noqa: ANN001, ARG001
        return WorkflowResult(run_id=run_id, status=RunStatus.PASSED, state={})

    monkeypatch.setattr(workers_module, "run_workflow", _stub_workflow)

    runner = build_runner(
        store=ArtifactStore(tmp_path / "artifacts"),
        example_dir=EXAMPLE_DIR,
        repo_root=REPO_ROOT,
        env=env,
        probe_factory=_probe_down,
    )
    outcome = runner(REQUEST, "api-p67-worker-unsafe")

    assert outcome.status is RunStatus.PASSED
    assert outcome.isolation["effective"] == "none"
    assert outcome.isolation["unsafe"] is True
    assert "unsafe" in outcome.isolation["reason"]


def test_trusted_local_path_still_degrades_without_switch(
    isolation_env: dict[str, str],
) -> None:
    """可信本地直调（``untrusted=False``）行为不变：降级 none + 写 reason，不抛异常。"""
    plan = resolve_sandbox(
        None,
        requested=IsolationMode.DOCKER,
        env=isolation_env,
        untrusted=False,
        probe=_probe_down(),
    )
    assert plan.effective is IsolationMode.NONE
    assert plan.unsafe is False
    assert "daemon" in plan.reason
