"""Phase 6 单元测试：``ProcessExecutor`` 的外层 argv 包装（沙箱钩子）。

要点：
* 内层 argv 仍然先过命令白名单，包装器只能"包一层"，不能替换校验；
* 包装后的可执行文件必须仍是裸命令名（由 PATH 解析），拒绝绝对路径；
* 未装包装器时行为与 Phase 5 完全一致（回归保护）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.errors import CommandNotAllowedError, ConfigurationError, ToolNotInstalledError
from app.runtime.process import ProcessExecutor

PYTHON = Path(sys.executable).name


def _wrapper(argv: list[str], cwd: Path, timeout_s: float | None = None) -> list[str]:
    return [PYTHON, "-c", "print('outer')"]


def test_plain_executor_unchanged(python_executor: ProcessExecutor) -> None:
    script = python_executor.cwd / "payload.py"
    script.write_text("print('plain')\n", encoding="utf-8")
    assert not python_executor.sandboxed
    result = python_executor.run("test.python", positionals=("payload.py",))
    assert result.exit_code == 0
    assert "plain" in result.stdout


def test_wrapper_receives_validated_inner_argv(python_executor: ProcessExecutor) -> None:
    seen: list[list[str]] = []

    def wrapper(argv, cwd, timeout_s):  # noqa: ANN001 - 测试内联签名
        seen.append(list(argv))
        return [PYTHON, "-c", "import sys;print('wrapped', len(sys.argv))"]

    executor = python_executor.with_argv_wrapper(wrapper)
    result = executor.run("test.python", positionals=("payload.py",))

    assert seen and seen[0][0] == PYTHON
    assert seen[0][-1] == "payload.py"
    assert result.exit_code == 0
    assert "wrapped" in result.stdout
    assert executor.sandboxed
    # argv[0] 记录的是外层可执行文件的**解析后**绝对路径
    assert result.argv[0].endswith(PYTHON)


def test_inner_whitelist_still_rejects_bad_args(python_executor: ProcessExecutor) -> None:
    called: list[str] = []

    def wrapper(argv, cwd, timeout_s):  # noqa: ANN001
        called.append("should-not-run")
        return [PYTHON]

    executor = python_executor.with_argv_wrapper(wrapper)
    with pytest.raises(CommandNotAllowedError):
        executor.run("test.python", positionals=("--evil",))
    assert called == []


def test_wrapper_receives_effective_timeout(python_executor: ProcessExecutor) -> None:
    seen: list[float | None] = []

    def wrapper(argv, cwd, timeout_s):  # noqa: ANN001
        seen.append(timeout_s)
        return [PYTHON, "-c", "print('ok')"]

    executor = python_executor.with_argv_wrapper(wrapper)
    executor.run("test.python")
    executor.run("test.python", timeout_s=7)

    # 未显式指定时传规格里的默认超时；指定时用调用方的值
    assert seen == [20.0, 7]


def test_wrapper_returning_absolute_path_is_rejected(python_executor: ProcessExecutor) -> None:
    executor = python_executor.with_argv_wrapper(lambda argv, cwd, timeout_s: [sys.executable])
    with pytest.raises(ConfigurationError):
        executor.run("test.python")


def test_wrapper_returning_empty_argv_is_rejected(python_executor: ProcessExecutor) -> None:
    executor = python_executor.with_argv_wrapper(lambda argv, cwd, timeout_s: [])
    with pytest.raises(ConfigurationError):
        executor.run("test.python")


def test_outer_executable_missing_is_not_installed(python_executor: ProcessExecutor) -> None:
    executor = python_executor.with_argv_wrapper(
        lambda argv, cwd, timeout_s: ["definitely-not-a-real-command"]
    )
    with pytest.raises(ToolNotInstalledError):
        executor.run("test.python")


def test_with_cwd_preserves_wrapper(python_executor: ProcessExecutor, tmp_path: Path) -> None:
    executor = python_executor.with_argv_wrapper(_wrapper)
    moved = executor.with_cwd(tmp_path)
    assert moved.sandboxed
    assert moved.cwd == tmp_path
    result = moved.run("test.python")
    assert "outer" in result.stdout


def test_wrapper_can_be_removed(python_executor: ProcessExecutor) -> None:
    script = python_executor.cwd / "payload.py"
    script.write_text("print('inner')\n", encoding="utf-8")
    executor = python_executor.with_argv_wrapper(_wrapper)
    restored = executor.with_argv_wrapper(None)
    assert not restored.sandboxed
    result = restored.run("test.python", positionals=("payload.py",))
    assert "outer" not in result.stdout
    assert "inner" in result.stdout
