"""Phase 6.6 单元测试：INFRA_FAULT 的收口机制（退出码 69）与 verify 的重试策略。

这里**不**模拟基础设施行为：只验证 Docker/MySQL/MinIO 不可达这一事件如何被
pytest 钩子（``tests/conftest.py``）和 ``scripts/verify.py`` 报告出来——
不伪装成断言失败、不 skip、不无限重试。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.support.infra_fault import (
    INFRA_FAULT_EXIT_CODE,
    INFRA_FAULT_PREFIX,
    InfrastructureFault,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # 必须注册到 sys.modules：被加载模块里若用 dataclass + ``from __future__ import
    # annotations``，dataclasses 会反查 ``sys.modules[cls.__module__]``。
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def conftest_module():
    return _load("cda_tests_conftest", REPO_ROOT / "tests" / "conftest.py")


@pytest.fixture(scope="module")
def verify_module():
    return _load("cda_verify_script", REPO_ROOT / "scripts" / "verify.py")


def test_makereport_rewrites_infra_fault(conftest_module, monkeypatch) -> None:
    """基础设施故障的 report 要带固定 banner，并进入待收口列表。"""
    monkeypatch.setattr(conftest_module, "_infra_faults", [])
    report = SimpleNamespace(outcome="failed", longrepr=None, when="call")
    call = SimpleNamespace(excinfo=SimpleNamespace(value=InfrastructureFault("MySQL test 不可达")))
    item = SimpleNamespace(nodeid="tests/integration/test_x.py::t")

    hook = conftest_module.pytest_runtest_makereport(item, call)
    next(hook)  # 跑到 `outcome = yield`
    with pytest.raises(StopIteration):  # 钩子收尾后生成器结束
        hook.send(SimpleNamespace(get_result=lambda: report))

    assert conftest_module._infra_faults and "MySQL test 不可达" in conftest_module._infra_faults[0]
    assert str(report.longrepr).startswith(INFRA_FAULT_PREFIX)


def test_makereport_leaves_normal_failures_alone(conftest_module, monkeypatch) -> None:
    monkeypatch.setattr(conftest_module, "_infra_faults", [])
    report = SimpleNamespace(outcome="failed", longrepr="assert 1 == 2", when="call")
    call = SimpleNamespace(excinfo=SimpleNamespace(value=AssertionError("assert 1 == 2")))
    item = SimpleNamespace(nodeid="tests/unit/test_x.py::t")

    hook = conftest_module.pytest_runtest_makereport(item, call)
    next(hook)
    with pytest.raises(StopIteration):
        hook.send(SimpleNamespace(get_result=lambda: report))

    assert conftest_module._infra_faults == []
    assert report.longrepr == "assert 1 == 2", "普通断言失败必须原样保留"


def test_sessionfinish_uses_dedicated_exit_code(conftest_module, monkeypatch) -> None:
    """有 INFRA_FAULT 时必须用 69 收口，而不是 1（断言失败）。"""
    monkeypatch.setattr(conftest_module, "_infra_faults", ["t（call）：MySQL test 不可达"])
    monkeypatch.setattr(conftest_module, "_skipped_reports", [])
    session = SimpleNamespace(
        config=SimpleNamespace(pluginmanager=SimpleNamespace(get_plugin=lambda _: None)),
        exitstatus=1,
    )
    conftest_module.pytest_sessionfinish(session, 1)
    assert session.exitstatus == INFRA_FAULT_EXIT_CODE


def test_sessionfinish_keeps_normal_failure_code(conftest_module, monkeypatch) -> None:
    monkeypatch.setattr(conftest_module, "_infra_faults", [])
    monkeypatch.setattr(conftest_module, "_skipped_reports", [])
    session = SimpleNamespace(
        config=SimpleNamespace(pluginmanager=SimpleNamespace(get_plugin=lambda _: None)),
        exitstatus=pytest.ExitCode.TESTS_FAILED,
    )
    conftest_module.pytest_sessionfinish(session, pytest.ExitCode.TESTS_FAILED)
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


def test_verify_retries_infra_fault_once_then_succeeds(verify_module, monkeypatch) -> None:
    codes = iter([INFRA_FAULT_EXIT_CODE, 0])
    monkeypatch.setattr(verify_module, "_run", lambda stage: (next(codes), 0.1))
    assert verify_module.main(["--only", "strict"]) == 0


def test_verify_stops_after_one_retry(verify_module, monkeypatch) -> None:
    calls: list[int] = []

    def _always_infra(stage):
        calls.append(1)
        return INFRA_FAULT_EXIT_CODE, 0.1

    monkeypatch.setattr(verify_module, "_run", _always_infra)
    assert verify_module.main(["--only", "strict"]) == INFRA_FAULT_EXIT_CODE
    assert len(calls) == 1 + verify_module.MAX_INFRA_RETRIES, "只允许重试一次，不能无限重试"


def test_verify_does_not_retry_assertion_failures(verify_module, monkeypatch) -> None:
    calls: list[int] = []

    def _assertion_failure(stage):
        calls.append(1)
        return 1, 0.1

    monkeypatch.setattr(verify_module, "_run", _assertion_failure)
    assert verify_module.main(["--only", "strict"]) == 1
    assert len(calls) == 1, "断言失败不重试（重试会把真问题藏起来）"


def test_verify_runs_lint_first(verify_module) -> None:
    """风格未收敛要在第一阶段失败，不能等 docker 仿真跑完才报。"""

    stages = verify_module._stages(sys.executable, REPO_ROOT)
    assert stages[0].name == "lint"
    assert "ruff" in stages[0].argv and "check" in stages[0].argv
    assert stages[0].argv[-2:] == list(verify_module.LINT_PATHS)
    assert all(stage.name != "lint" for stage in stages[1:]), "lint 只能出现一次"


def test_verify_lint_command_is_overridable(verify_module, monkeypatch) -> None:
    monkeypatch.setenv(verify_module.RUFF_ENV, "python -m ruff")
    assert verify_module._ruff_argv() == ["python", "-m", "ruff", "check", "app", "tests"]
