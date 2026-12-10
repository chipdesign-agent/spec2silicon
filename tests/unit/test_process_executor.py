"""进程执行器测试：真实起子进程，验证白名单、超时、环境隔离与输出截断。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from app.errors import CommandNotAllowedError, ConfigurationError, ToolNotInstalledError
from app.runtime.process import TIMEOUT_EXIT_CODE, ProcessExecutor, observe_tool_calls
from app.runtime.whitelist import CommandRegistry, CommandSpec


def _script(tmp_path: Path, body: str, name: str = "probe_script.py") -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def test_run_returns_real_output_and_zero_exit(python_executor: ProcessExecutor, tmp_path: Path):
    script = _script(tmp_path, "print('hello-from-subprocess')\n")

    result = python_executor.run("test.python", positionals=(str(script),))

    assert result.exit_code == 0
    assert result.ok is True
    assert "hello-from-subprocess" in result.stdout
    assert result.argv[0] == sys.executable or result.argv[0].endswith(Path(sys.executable).name)


def test_nonzero_exit_is_reported_but_is_not_a_verdict(
    python_executor: ProcessExecutor, tmp_path: Path
):
    script = _script(tmp_path, "import sys\nsys.exit(3)\n")

    result = python_executor.run("test.python", positionals=(str(script),))

    assert result.exit_code == 3
    assert result.ok is False
    assert result.timed_out is False


def test_timeout_is_reported_with_dedicated_exit_code(
    python_executor: ProcessExecutor, tmp_path: Path
):
    script = _script(tmp_path, "import time\ntime.sleep(10)\n")

    result = python_executor.run("test.python", positionals=(str(script),), timeout_s=0.4)

    assert result.timed_out is True
    assert result.exit_code == TIMEOUT_EXIT_CODE
    assert result.duration_s < 5.0


def test_tool_observer_sees_real_calls_from_clones_only_inside_context(
    python_executor: ProcessExecutor, tmp_path: Path,
):
    script = _script(tmp_path, "print('observed')\n")
    seen = []
    with observe_tool_calls(lambda start, end, result: seen.append((start, end, result))):
        result = python_executor.with_cwd(tmp_path).run("test.python", positionals=(str(script),))
        with pytest.raises(CommandNotAllowedError):
            python_executor.run("not.registered")
    python_executor.run("test.python", positionals=(str(script),))
    (start, end, observed), = seen
    assert start <= end and start.tzinfo is not None and end.tzinfo is not None
    assert observed is result and observed.stdout.strip() == "observed"


def test_missing_executable_maps_to_not_installed(tmp_path: Path):
    registry = CommandRegistry([CommandSpec(key="ghost", executable="cda-ghost-tool-xyz")])
    executor = ProcessExecutor(registry, base_env={"PATH": "/nonexistent"}, default_cwd=tmp_path)

    assert executor.is_available("ghost") is False
    with pytest.raises(ToolNotInstalledError) as excinfo:
        executor.run("ghost")
    assert excinfo.value.code == "NOT_INSTALLED"


def test_only_whitelisted_env_reaches_the_child(python_executor: ProcessExecutor, tmp_path: Path):
    script = _script(
        tmp_path,
        "import os\nprint(os.environ.get('CDA_ALLOWED', 'MISSING'))\n"
        "print(os.environ.get('CDA_SECRET', 'MISSING'))\n",
    )
    # 父进程里存在 CDA_SECRET（模拟 API Key），但不在 PASSTHROUGH_ENV 内
    os.environ.setdefault("CDA_SECRET", "should-not-leak")
    try:
        result = python_executor.run(
            "test.python", positionals=(str(script),), env={"CDA_ALLOWED": "yes"}
        )
    finally:
        os.environ.pop("CDA_SECRET", None)

    lines = result.stdout.strip().splitlines()
    assert lines == ["yes", "MISSING"]


def test_env_outside_allowlist_is_refused_before_spawn(
    python_executor: ProcessExecutor, tmp_path: Path
):
    script = _script(tmp_path, "print('x')\n")
    with pytest.raises(CommandNotAllowedError):
        python_executor.run(
            "test.python", positionals=(str(script),), env={"CDA_SECRET": "leak"}
        )


def test_positional_with_shell_metacharacters_is_refused(
    python_executor: ProcessExecutor,
):
    with pytest.raises(CommandNotAllowedError):
        python_executor.run("test.python", positionals=("a; rm -rf /",))


def test_cwd_is_applied(python_executor: ProcessExecutor, tmp_path: Path):
    script = _script(tmp_path, "import os\nprint(os.getcwd())\n")

    result = python_executor.run("test.python", positionals=(str(script),))

    assert Path(result.stdout.strip()) == Path(str(tmp_path)).resolve() or (
        Path(result.stdout.strip()) == tmp_path
    )


def test_output_is_truncated_when_too_large(tmp_path: Path):
    registry = CommandRegistry(
        [
            CommandSpec(
                key="test.python",
                executable=Path(sys.executable).name,
                allow_positionals=True,
                max_positionals=4,
            )
        ]
    )
    base_env = {
        "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")]),
        "HOME": os.environ.get("HOME", str(tmp_path)),
    }
    executor = ProcessExecutor(
        registry, base_env=base_env, default_cwd=tmp_path, max_output_bytes=64
    )
    script = _script(tmp_path, "print('x' * 500)\n")

    result = executor.run("test.python", positionals=(str(script),))

    assert result.stdout_truncated is True
    assert result.truncated_bytes > 400
    assert len(result.stdout.encode("utf-8")) <= 64


# --------------------------------------------------------------------------- 脱离式启动


def _detached_executor(tmp_path: Path, *, detachable: bool) -> ProcessExecutor:
    registry = CommandRegistry(
        [
            CommandSpec(
                key="test.daemon",
                executable=Path(sys.executable).name,
                allow_positionals=True,
                max_positionals=1,
                detachable=detachable,
            )
        ]
    )
    return ProcessExecutor(
        registry,
        base_env={"PATH": str(Path(sys.executable).parent)},
        default_cwd=tmp_path,
    )


def test_spawn_detached_refuses_commands_without_the_flag(tmp_path: Path):
    executor = _detached_executor(tmp_path, detachable=False)

    with pytest.raises(CommandNotAllowedError):
        executor.spawn_detached("test.daemon", positionals=("dump.vcd",))


def test_spawn_detached_refuses_inside_sandbox(tmp_path: Path):
    executor = _detached_executor(tmp_path, detachable=True)
    sandboxed = executor.with_argv_wrapper(lambda argv, cwd, timeout: argv)

    with pytest.raises(ConfigurationError):
        sandboxed.spawn_detached("test.daemon", positionals=("dump.vcd",))
