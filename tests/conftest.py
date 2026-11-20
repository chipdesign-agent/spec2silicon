"""公共测试夹具。"""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.runtime.process import ProcessExecutor
from app.runtime.whitelist import CommandRegistry, CommandSpec
from app.storage.artifact_store import ArtifactStore
from tests.support.infra_fault import (
    INFRA_FAULT_EXIT_CODE,
    INFRA_FAULT_PREFIX,
    InfrastructureFault,
)

#: CI 严格模式开关（由根 Makefile / scripts 设置）：任何 skip 都算失败
STRICT_CI_ENV = "CDA_STRICT_CI"

#: 资源类压测用例开关：置 1 才跑 ``docker_stress``（``make docker-stress``）
DOCKER_STRESS_ENV = "CDA_DOCKER_STRESS"

#: 显式跳过隔离测试的开关（仅限无 Docker 的开发机）；即使跳过也必须在结尾醒目播报
DOCKER_SKIP_ENV = "CDA_SKIP_DOCKER_TESTS"

#: 测试期间禁用仓库根 .env 的自动加载，避免本机凭据影响用例结论
ENV_FILE_ISOLATION_ENV = "CHIPDESIGN_ENV_FILE"

#: 补丁契约口径相关环境变量（E1.7）：测试一律从“代码默认值”开始
CONTRACT_ENV_VARS = (
    "CONTRACT_MODE",
    "MAX_EDIT_RATIO",
    "MAX_HUNKS",
    "MAX_ABS_CHANGED_LINES",
    "REWRITE_RATIO",
)

_skipped_reports: list[str] = []
_infra_faults: list[str] = []


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """``docker_stress`` 默认不收集执行：必须显式开启。

    开启方式（任一）：``CDA_DOCKER_STRESS=1``（``make docker-stress`` 已设）或
    ``-m docker_stress``。默认路径（``pytest tests`` / ``make verify``）与普通 docker
    用例保持一致，不会因为资源压测把引擎打挂。
    """
    if os.environ.get(DOCKER_STRESS_ENV) == "1":
        return
    if "docker_stress" in (config.option.markexpr or ""):
        return
    kept: list[pytest.Item] = []
    deselected: list[pytest.Item] = []
    for item in items:
        (deselected if item.get_closest_marker("docker_stress") else kept).append(item)
    if not deselected:
        return
    config.hook.pytest_deselected(items=deselected)
    items[:] = kept


@pytest.fixture(autouse=True)
def _isolate_project_env_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """所有用例默认不加载仓库根的 .env（需要时用例自己显式传路径）。"""
    monkeypatch.setenv(ENV_FILE_ISOLATION_ENV, "")


@pytest.fixture(autouse=True)
def _isolate_contract_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """所有用例默认从契约的代码默认值开始。

    门禁脚本（``make p55-gate`` / ``scripts/verify.py``）会在自己进程里注入
    ``CONTRACT_MODE=strict``；如果它漏到 pytest 环境，"默认口径是 soft"一类
    断言会假失败，而"strict 复现 v1"一类断言会变成什么都没验证。
    """
    for name in CONTRACT_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.skipped:
        _skipped_reports.append(f"{report.nodeid}（{report.when}）")


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    """把 :class:`InfrastructureFault` 与普通断言失败区分开。

    用例里用 ``pytest.fail`` 表达“断言不成立”；daemon 不可达则抛
    ``InfrastructureFault``——“机器坏了”不能被当成“代码坏了”，也不能 skip 成通过。
    """
    outcome = yield
    report = outcome.get_result()
    if call.excinfo is None or not isinstance(call.excinfo.value, InfrastructureFault):
        return
    text = str(call.excinfo.value) or call.excinfo.value.__class__.__name__
    _infra_faults.append(f"{item.nodeid}（{report.when}）：{text}")
    report.outcome = "failed"
    report.longrepr = f"{INFRA_FAULT_PREFIX}\n{text}"


def _write(session: pytest.Session, message: str) -> None:
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_line(message)
    else:  # pragma: no cover - 仅在自定义 reporter 下
        print(message)


def _docker_skip_banner() -> str:
    """显式跳过隔离测试时，在会话结尾打印不会被 capture 吞掉的横幅。"""
    line = "!" * 78
    return "\n".join(
        [
            line,
            f"!! 本次未执行隔离测试（{DOCKER_SKIP_ENV}=1）——C-1..C-7 逃逸断言一条都没跑",
            f"!! 被跳过的用例：{len(_skipped_reports)} 个；结果不得当作隔离已验证",
            line,
        ]
    )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """CI 严格模式不许“静默跳过”；基础设施故障用专用退出码收口。"""
    del exitstatus
    if os.environ.get(DOCKER_SKIP_ENV, "").strip() == "1":
        _write(session, _docker_skip_banner())
    if _infra_faults:
        lines = [
            f"{INFRA_FAULT_PREFIX}（{len(_infra_faults)} 处）——这不是断言失败：",
        ]
        lines.extend(f"  - {item}" for item in _infra_faults[:20])
        lines.append(
            f"请先修复基础设施（`docker info` 退出码应为 0）后重跑；"
            f"本轮退出码 {INFRA_FAULT_EXIT_CODE}（EX_UNAVAILABLE）"
        )
        _write(session, "\n".join(lines))
        session.exitstatus = INFRA_FAULT_EXIT_CODE
        return
    if os.environ.get(STRICT_CI_ENV) != "1" or not _skipped_reports:
        return
    lines = [f"CI 严格模式（{STRICT_CI_ENV}=1）下不允许跳过用例，共 {len(_skipped_reports)} 个："]
    lines.extend(f"  - {item}" for item in _skipped_reports)
    _write(session, "\n".join(lines))
    session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture()
def run_id() -> str:
    return "run-test-0001"


@pytest.fixture()
def store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


@pytest.fixture()
def make_ref(store: ArtifactStore, run_id: str):
    def _make(name: str = "fifo.v", version_hint: int = 1) -> ArtifactRef:
        ref = store.put_text(
            run_id=run_id,
            name=f"sample{version_hint}",
            text=f"// {name} v{version_hint}\nmodule fifo; endmodule\n",
            kind=ArtifactKind.RTL,
            filename=name,
        )
        return ref

    return _make


def _python_command_spec(**overrides) -> CommandSpec:
    """用当前解释器组装一条白名单命令，用于真实执行子进程。"""
    executable = Path(sys.executable).name
    params = {
        "key": "test.python",
        "executable": executable,
        "max_positionals": 4,
        "allow_positionals": True,
        "default_timeout_s": 20.0,
        "allow_env": frozenset({"CDA_ALLOWED"}),
    }
    params.update(overrides)
    return CommandSpec(**params)


@pytest.fixture()
def python_executor(tmp_path: Path) -> ProcessExecutor:
    venv_bin = str(Path(sys.executable).parent)
    base_env = {
        "PATH": os.pathsep.join([venv_bin, os.environ.get("PATH", "")]),
        "HOME": os.environ.get("HOME", str(tmp_path)),
        "LANG": "C.UTF-8",
    }
    return ProcessExecutor(
        CommandRegistry([_python_command_spec()]), base_env=base_env, default_cwd=tmp_path
    )


@pytest.fixture()
def fake_tool_factory(tmp_path: Path):
    """在临时目录里造一个假可执行文件，并把它的目录塞进 PATH。"""

    def _factory(name: str, output: str) -> Path:
        bin_dir = tmp_path / f"bin-{name}"
        bin_dir.mkdir(parents=True, exist_ok=True)
        script = bin_dir / name
        script.write_text(f"#!/bin/sh\necho \"{output}\"\n", encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return bin_dir

    return _factory


@pytest.fixture()
def executor_with_path(tmp_path: Path):
    """构造一个 PATH 可定制的执行器工厂。

    ``isolated=True`` 时 PATH **只含** ``extra_path``：验证"工具缺失"必须这样做，
    否则宿主的 PATH（例如 ``make verify`` 下必然带上的 EDA bin）会让真实可执行文件
    漏进来，测试结论随机器环境漂移。
    """

    def _factory(extra_path: Path, *, isolated: bool = False) -> ProcessExecutor:
        path = (
            str(extra_path)
            if isolated
            else os.pathsep.join([str(extra_path), os.environ.get("PATH", "")])
        )
        base_env = {
            "PATH": path,
            "HOME": os.environ.get("HOME", str(tmp_path)),
        }
        return ProcessExecutor(
            CommandRegistry(), base_env=base_env, default_cwd=tmp_path
        )

    return _factory


class _StubState:
    """本地桩端点的可调参数（只服务测试，不冒充真实模型）。"""

    def __init__(self) -> None:
        self.status = 200
        self.reply_text = "OK"
        self.raw_body: str | None = None
        self.requests: list[dict] = []
        self.headers: list[dict] = []


class _StubHandler(BaseHTTPRequestHandler):
    state: _StubState

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"raw": raw}
        self.state.requests.append(payload)
        self.state.headers.append(dict(self.headers))
        if self.state.raw_body is not None:
            body = self.state.raw_body.encode("utf-8")
        else:
            body = json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": self.state.reply_text,
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                },
                ensure_ascii=False,
            ).encode("utf-8")
        self.send_response(self.state.status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:  # 静默，避免污染测试输出
        return


@pytest.fixture()
def llm_stub(tmp_path: Path):
    """本地 OpenAI 兼容桩端点（127.0.0.1），**不是真实模型**。

    只用于验证传输/录制/回放的机制：响应文本由测试指定，报告里必须写清来源。
    """
    state = _StubState()
    handler = type("BoundStubHandler", (_StubHandler,), {"state": state})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state.base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"  # type: ignore[attr-defined]
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
