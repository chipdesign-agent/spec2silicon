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

#: 存储分层集成用例开关：置 1 才收集 ``storage_docker``（``make storage-it``）
STORAGE_IT_ENV = "CDA_STORAGE_IT"

#: 真实变异 campaign 开关：置 1 才收集 ``mutation_real``（``make mutation-it``）。
#: 一次 campaign 要真实编译并仿真 30+ 次，默认门禁不该有这种成本。
MUTATION_IT_ENV = "CDA_MUTATION_IT"

#: 存储分层相关环境变量：测试一律从"未配置 = 纯本地"开始，不受本机 .env 影响。
#: 三 profile 与迁移账号必须全部隔离，避免 test 用例误连 main 或继承宿主凭据。
STORAGE_ENV_VARS = (
    "CDA_STORAGE_BACKEND",
    "CDA_STORAGE_DATA_ROOT",
    "CDA_WSL_HOME",
    "CDA_MYSQL_PROFILE",
    "CDA_MYSQL_HOST",
    "CDA_MYSQL_PORT",
    "CDA_MYSQL_USER",
    "CDA_MYSQL_PASSWORD",
    "CDA_MYSQL_DATABASE",
    "CDA_MYSQL_TABLE",
    "CDA_MYSQL_MAIN_HOST",
    "CDA_MYSQL_MAIN_PORT",
    "CDA_MYSQL_MAIN_USER",
    "CDA_MYSQL_MAIN_PASSWORD",
    "CDA_MYSQL_MAIN_DATABASE",
    "CDA_MYSQL_TEST_HOST",
    "CDA_MYSQL_TEST_PORT",
    "CDA_MYSQL_TEST_USER",
    "CDA_MYSQL_TEST_PASSWORD",
    "CDA_MYSQL_TEST_DATABASE",
    "CDA_MYSQL_SCRATCH_HOST",
    "CDA_MYSQL_SCRATCH_PORT",
    "CDA_MYSQL_SCRATCH_USER",
    "CDA_MYSQL_SCRATCH_PASSWORD",
    "CDA_MYSQL_SCRATCH_DATABASE",
    "CDA_MYSQL_MAIN_MIGRATION_USER",
    "CDA_MYSQL_MAIN_MIGRATION_PASSWORD",
    "CDA_MYSQL_TEST_MIGRATION_USER",
    "CDA_MYSQL_TEST_MIGRATION_PASSWORD",
    "CDA_MYSQL_SCRATCH_MIGRATION_USER",
    "CDA_MYSQL_SCRATCH_MIGRATION_PASSWORD",
    "CDA_ALLOW_MAIN_DDL",
    "CDA_MINIO_ENDPOINT",
    "CDA_MINIO_ACCESS_KEY",
    "CDA_MINIO_SECRET_KEY",
    "CDA_MINIO_BUCKET",
    "CDA_MINIO_MAIN_BUCKET",
    "CDA_MINIO_TEST_BUCKET",
    "CDA_MINIO_SCRATCH_BUCKET",
    "CDA_MINIO_MAIN_QUOTA_GIB",
    "CDA_MINIO_TEST_QUOTA_GIB",
    "CDA_MINIO_SCRATCH_QUOTA_GIB",
    "CDA_MINIO_SECURE",
    "CDA_MINIO_REGION",
)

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

#: 运行期资源/工作区环境变量（阶段 5）：不继承宿主配置，用例自己显式设置
RUNTIME_ENV_VARS = (
    "CDA_WORK_DIR",
    "CDA_WORK_RETAIN_HOURS",
    "CDA_RESOURCE_PROFILE",
    "CDA_MAX_CPUS",
    "CDA_MAX_MEMORY_MIB",
    "CDA_MAX_TIMEOUT_S",
    "EDA_DOCKER_CPUS",
    "EDA_DOCKER_MEMORY",
    "EDA_DOCKER_PIDS_LIMIT",
)

_skipped_reports: list[str] = []
_infra_faults: list[str] = []

#: 仓库根：进程 CWD 失效时用绝对路径重建
REPO_ROOT = Path(__file__).resolve().parents[1]


def _ensure_working_directory() -> None:
    """修复 docker 用例之后进程 CWD 的间歇性失效。

    Docker Desktop 在 ``/mnt/c``（drvfs）上做 bind mount 并密集读写后，宿主机
    进程的 ``getcwd()`` 会间歇返回 ``ENOENT``——目录本身仍可访问，``chdir`` 到绝对
    路径也能成功，只有"从 inode 反查当前路径"这一步失败。CWD 一旦失效，后续依赖
    相对路径的用例（``monkeypatch.chdir`` 会先读旧 CWD、``ProcessExecutor`` 默认取
    ``Path.cwd()``）会集体报 ``FileNotFoundError``，与断言无关。

    这里只在探测失败时用绝对路径重建 CWD；不改断言、不改被测代码。
    """
    try:
        os.getcwd()
    except OSError:
        os.chdir("/")
        os.chdir(REPO_ROOT)


def pytest_runtest_setup(item: pytest.Item) -> None:
    _ensure_working_directory()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """``docker_stress``、``storage_docker`` 与 ``mutation_real`` 默认不收集：必须显式开启。

    开启方式（任一）：``CDA_DOCKER_STRESS=1``（``make docker-stress`` 已设）或
    ``-m docker_stress``；存储分层同理用 ``CDA_STORAGE_IT=1``（``make storage-it``）；
    变异战役用 ``CDA_MUTATION_IT=1``（``make mutation-it``）。
    默认路径（``pytest tests`` / ``make verify``）不会因为本机没有这些容器或工具而失败，
    也不会把"没跑"伪装成"跑过"——被排除的用例会在 ``pytest_deselected`` 里显式列出。
    """
    markers = config.option.markexpr or ""
    enabled: set[str] = set()
    if os.environ.get(DOCKER_STRESS_ENV) == "1" or "docker_stress" in markers:
        enabled.add("docker_stress")
    if os.environ.get(STORAGE_IT_ENV) == "1" or "storage_docker" in markers:
        enabled.add("storage_docker")
    if os.environ.get(MUTATION_IT_ENV) == "1" or "mutation_real" in markers:
        enabled.add("mutation_real")
    if len(enabled) == 3:
        return
    kept: list[pytest.Item] = []
    deselected: list[pytest.Item] = []
    for item in items:
        closest = {"docker_stress", "storage_docker", "mutation_real"} & {
            mark.name for mark in item.iter_markers()
        }
        (deselected if closest - enabled else kept).append(item)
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


@pytest.fixture(autouse=True)
def _isolate_storage_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """所有用例默认从"未配置远程存储 = 纯本地"开始。

    仓库根 ``.env`` 现在带 Phase 7 的 ``CDA_*`` 块；若让它漏进 pytest，本来测本地
    行为的用例会去连 MinIO/MySQL（或因为 fail-closed 直接失败）。存储分层自己的用例
    显式构造环境变量，不依赖宿主配置。
    """
    for name in STORAGE_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _isolate_runtime_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """所有用例默认不继承宿主的工作区与资源档位配置。

    宿主机若在 shell 里导出了 ``CDA_WORK_DIR`` 或 ``CDA_RESOURCE_PROFILE``，
    测 ``scratch`` 位置与档位取值的用例会随机器漂移；需要这些环境变量的用例
    自己显式设置。
    """
    for name in RUNTIME_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.skipped:
        _skipped_reports.append(f"{report.nodeid}（{report.when}）")


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    """把 :class:`InfrastructureFault` 与普通断言失败区分开。

    用例里用 ``pytest.fail`` 表达"断言不成立"；Docker/MySQL/MinIO 不可达则抛
    ``InfrastructureFault``——"机器坏了"不能被当成"代码坏了"，也不能 skip 成通过。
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
            "请先修复基础设施（Docker daemon、MySQL test 库或 MinIO test 桶）后重跑；"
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
def repo_evidence_root():
    """仓库内测试产物根的**公共约定**：目录名必须带进程号。

    为什么需要：部分链路要求候选 RTL 落在仓库内（``CocotbSimulation.relative_rtl``
    会直接拒绝越界路径），所以不能用 ``tmp_path``；而固定目录名会让两个同时运行的
    pytest 进程互相清掉对方的证据根——实测表现为“取证中途 ``results.xml`` 消失”
    （``ArtifactNotFoundError``），是假阴性而不是产品缺陷。

    约定：``scratch/pytest-evidence/<name>-<pid>``，用完由使用者整体销毁。
    需要仓库内落盘的用例一律走这个夹具，不要再写固定目录名。

    命名注意：不能以 ``pytest_`` 开头——pytest 会把 conftest 里该前缀的属性当成钩子注册。
    """

    def _root(name: str) -> Path:
        return REPO_ROOT / "scratch" / "pytest-evidence" / f"{name}-{os.getpid()}"

    return _root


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
