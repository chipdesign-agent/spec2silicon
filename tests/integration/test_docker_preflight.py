"""Phase E1.5：隔离测试的前置行为（不需要容器/daemon 也能跑）。

锁住两条刚固化的约定：
1. 沙箱镜像缺失 → ``InfrastructureFault``（由 ``tests/conftest.py`` 收口为退出码 69），
   **不再** ``pytest.skip`` 成“通过”；
2. 唯一的跳过开关 ``CDA_SKIP_DOCKER_TESTS=1`` 必须打印醒目横幅“本次未执行隔离测试”。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import conftest as tests_conftest
from tests.integration.test_docker_isolation import (
    DEFAULT_IMAGE,
    SKIP_ENV,
    _announce_skip,
    _require_image,
    _skip_banner,
)
from tests.integration.test_docker_isolation import (
    plan as isolation_plan_fixture,
)
from tests.support.infra_fault import INFRA_FAULT_EXIT_CODE, InfrastructureFault

REPO_ROOT = Path(__file__).resolve().parents[2]
BOGUS_IMAGE = "cda-eda:definitely-not-there-e15"

SUBPROCESS_TEST = f"""
from tests.integration.test_docker_isolation import _require_image


def test_missing_image_is_infra_fault() -> None:
    _require_image("{BOGUS_IMAGE}")
"""


def test_default_image_is_pinned_to_69() -> None:
    """6.5/6.8 已被 prune；常量必须指向当前唯一可用的 6.9（否则裸 pytest 会退化成跳过）。"""
    assert DEFAULT_IMAGE == "cda-eda:6.9"


def test_missing_image_exits_with_69() -> None:
    """镜像缺失 → InfrastructureFault → pytest 退出码 69（真实子进程验证）。"""
    assert INFRA_FAULT_EXIT_CODE == 69

    with pytest.raises(InfrastructureFault) as excinfo:
        _require_image(BOGUS_IMAGE)
    assert BOGUS_IMAGE in str(excinfo.value)

    # 必须放在 tests/ 子树下，否则 tests/conftest.py 不会加载，退出码就不是 69
    tmp_file = REPO_ROOT / "tests" / "integration" / "_tmp_missing_image_test.py"
    tmp_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file.write_text(SUBPROCESS_TEST, encoding="utf-8")
    try:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT)
        env.pop(SKIP_ENV, None)
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", str(tmp_file), "-q", "-p", "no:cacheprovider"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            env=env,
            timeout=300,
            check=False,
        )
    finally:
        tmp_file.unlink(missing_ok=True)

    combined = completed.stdout + completed.stderr
    assert completed.returncode == INFRA_FAULT_EXIT_CODE, combined[-2500:]
    assert "INFRA_FAULT" in combined, combined[-2500:]
    assert "skipped" not in combined.lower(), combined[-2500:]


def test_explicit_skip_prints_banner(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """CDA_SKIP_DOCKER_TESTS=1 → 跳过，但必须打横幅（不允许静默）。"""
    assert "本次未执行隔离测试" in _skip_banner("单元测试")
    # 会话结尾的横幅（不被 pytest capture 吞掉的那一份）
    assert "本次未执行隔离测试" in tests_conftest._docker_skip_banner()

    with pytest.raises(pytest.skip.Exception) as excinfo:
        _announce_skip("单元测试", log=False)
    captured = capsys.readouterr()
    assert "本次未执行隔离测试" in captured.err
    assert "单元测试" in captured.err
    assert "本次未执行隔离测试" in str(excinfo.value)

    # 夹具的真实入口：设了开关就在探测 daemon 之前跳过（所以无 Docker 也能断言）
    monkeypatch.setenv(SKIP_ENV, "1")
    with pytest.raises(pytest.skip.Exception):
        isolation_plan_fixture.__wrapped__()
    assert "本次未执行隔离测试" in capsys.readouterr().err

    # 关掉开关后不应再跳过（会继续往下走，这里只验证不再抛 skip）
    monkeypatch.delenv(SKIP_ENV, raising=False)
    monkeypatch.setenv("EDA_DOCKER_IMAGE", BOGUS_IMAGE)
    with pytest.raises(InfrastructureFault):
        isolation_plan_fixture.__wrapped__()
