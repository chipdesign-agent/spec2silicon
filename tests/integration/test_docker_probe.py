"""Phase 6 集成测试：对**真实** docker CLI 的探测与沙箱决策一致性。

不 skip：本机没有 daemon 也是有效结论（必须报 ``ERROR``/``NOT_INSTALLED``），
重点在于"探测结论必须与真实 ``docker info`` 输出一致"，不允许假 OK。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.errors import ToolNotInstalledError
from app.models.enums import IsolationMode, ToolStatus
from app.runtime.env import with_eda_on_path
from app.runtime.isolation import probe_docker, resolve_sandbox
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor
from app.runtime.whitelist import CommandRegistry

REPO_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.integration


def _executor() -> ProcessExecutor:
    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    return ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(base_env), default_cwd=REPO_ROOT
    )


def test_probe_matches_real_docker_info() -> None:
    executor = _executor()
    probe = probe_docker(executor)

    assert probe.status in {ToolStatus.OK, ToolStatus.NOT_INSTALLED, ToolStatus.ERROR}
    try:
        raw = executor.run("docker.info", timeout_s=30)
    except ToolNotInstalledError:
        assert probe.status is ToolStatus.NOT_INSTALLED
        return

    raw_says_ok = raw.exit_code == 0 and "Server Version:" in raw.combined_output
    assert probe.usable == raw_says_ok, f"探测结论与真实输出不一致：{raw.summary()}"
    if probe.usable:
        assert probe.client_version, "daemon 可用时必须解析出 Server Version"
    else:
        assert probe.detail, "不可用时必须给出原因（不得只报 OK/ERROR 无细节）"


def test_sandbox_decision_follows_probe() -> None:
    executor = _executor()
    env = {"EDA_ISOLATION": "docker", "EDA_DOCKER_IMAGE": "alpine:3.20"}
    plan = resolve_sandbox(executor, requested=IsolationMode.DOCKER, env=env)

    expected = plan.probe is not None and plan.probe.usable
    assert plan.sandboxed == expected
    if plan.sandboxed:
        assert plan.image == "alpine:3.20"
    else:
        assert plan.effective is IsolationMode.NONE
        assert plan.reason, "降级必须写清原因"
