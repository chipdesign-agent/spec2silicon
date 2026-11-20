"""命令白名单测试（红线 5：LLM 不能构造任意命令）。"""

from __future__ import annotations

import pytest

from app.errors import CommandNotAllowedError
from app.runtime.whitelist import DEFAULT_COMMANDS, CommandRegistry, CommandSpec

REGISTRY = CommandRegistry()


def test_default_whitelist_contains_the_phase1_tools():
    keys = REGISTRY.keys()
    for expected in ("verilator.version", "make.run", "sby.run", "openroad.run", "docker.info"):
        assert expected in keys
    assert len(DEFAULT_COMMANDS) == len(keys)  # 无重复 key


def test_build_returns_argv_without_shell():
    argv = REGISTRY.build("verilator.version")
    assert argv == ["verilator", "--version"]
    assert isinstance(argv, list)


def test_unknown_command_key_is_rejected():
    with pytest.raises(CommandNotAllowedError) as excinfo:
        REGISTRY.build("rm.rf")
    assert excinfo.value.code == "COMMAND_NOT_ALLOWED"


def test_flag_outside_allowlist_is_rejected():
    with pytest.raises(CommandNotAllowedError):
        REGISTRY.build("verilator.lint", flags=("--output-split",))


@pytest.mark.parametrize(
    "positional",
    [
        "a; rm -rf /",
        "$(whoami)",
        "file.v && echo pwned",
        "`id`",
        "../etc/passwd",
        "-Wno-fatal",
        "file|tee",
        "file\nsecond",
    ],
)
def test_dangerous_positionals_are_rejected(positional: str):
    with pytest.raises(CommandNotAllowedError):
        REGISTRY.build("make.run", positionals=(positional,))


def test_too_many_positionals_are_rejected():
    too_many = tuple(f"target{i}" for i in range(17))
    with pytest.raises(CommandNotAllowedError):
        REGISTRY.build("make.run", positionals=too_many)


def test_positionals_on_command_without_positionals_are_rejected():
    with pytest.raises(CommandNotAllowedError):
        REGISTRY.build("verilator.version", positionals=("extra",))


def test_env_outside_allowlist_is_rejected():
    with pytest.raises(CommandNotAllowedError):
        REGISTRY.build("make.run", env={"LD_PRELOAD": "/tmp/evil.so"})


def test_allowed_env_is_accepted_but_must_be_clean():
    argv = REGISTRY.build("make.run", env={"SIM": "verilator"})
    assert argv[0] == "make"
    with pytest.raises(CommandNotAllowedError):
        REGISTRY.build("make.run", env={"SIM": "verilator; rm -rf /"})


def test_specs_must_not_hardcode_executable_paths():
    with pytest.raises(ValueError):
        CommandSpec(key="x", executable="/usr/bin/verilator")


def test_duplicate_registration_is_rejected():
    registry = CommandRegistry([CommandSpec(key="a", executable="echo")])
    with pytest.raises(ValueError):
        registry.register(CommandSpec(key="a", executable="echo"))


def test_make_positionals_accept_real_relative_paths():
    argv = REGISTRY.build(
        "make.run", flags=("-C",), positionals=("examples/fifo", "SIM=verilator")
    )
    assert argv == ["make", "-C", "examples/fifo", "SIM=verilator"]
