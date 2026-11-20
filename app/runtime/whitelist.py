"""命令白名单（红线 5）。

设计原则：
* 调用方只能给"已注册的命令 key + 受限参数"，永远拿不到"任意 argv"能力；
* 参数逐个校验，拒绝 shell 元字符、拒绝以 ``-`` 开头的伪 flag、拒绝 ``..``；
* ``subprocess`` 一律 ``shell=False``（见 :mod:`app.runtime.process`）。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from app.errors import CommandNotAllowedError

MAX_POSITIONAL_LENGTH = 512

#: 传入参数中一旦出现即拒绝（防止拼接出 shell 语义）
FORBIDDEN_CHARS = frozenset(";&|`$><\n\r\\\"'*?[]{}()~!%")

#: 默认允许的 positionals 形态：字母数字、点、下划线、连字符、斜杠、加号、逗号、等号
DEFAULT_POSITIONAL_PATTERN = re.compile(r"^[A-Za-z0-9._/+,=:@-]+$")


@dataclass(frozen=True)
class CommandSpec:
    """一条白名单命令的静态定义。"""

    key: str
    executable: str
    fixed_args: tuple[str, ...] = ()
    allowed_flags: frozenset[str] = frozenset()
    allow_positionals: bool = False
    positional_pattern: re.Pattern[str] = DEFAULT_POSITIONAL_PATTERN
    max_positionals: int = 0
    allow_env: frozenset[str] = frozenset()
    default_timeout_s: float = 180.0
    description: str = ""

    def __post_init__(self) -> None:
        if not self.key:
            raise ValueError("CommandSpec.key 不能为空")
        if not self.executable:
            raise ValueError("CommandSpec.executable 不能为空")
        if "/" in self.executable or "\\" in self.executable:
            raise ValueError(
                f"executable 必须是裸命令名（由 PATH 解析），不得写死路径: {self.executable!r}"
            )
        if self.allow_positionals and self.max_positionals <= 0:
            raise ValueError(f"{self.key}: 允许 positionals 时必须指定 max_positionals")
        if not self.allow_positionals and self.max_positionals:
            raise ValueError(f"{self.key}: max_positionals 需要 allow_positionals=True")
        for flag in self.allowed_flags:
            if not flag.startswith("-"):
                raise ValueError(f"{self.key}: flag 必须以 '-' 开头: {flag!r}")


def _spec(
    key: str,
    executable: str,
    *,
    fixed_args: Sequence[str] = (),
    flags: Iterable[str] = (),
    positionals: int = 0,
    env: Iterable[str] = (),
    timeout: float = 180.0,
    description: str = "",
) -> CommandSpec:
    return CommandSpec(
        key=key,
        executable=executable,
        fixed_args=tuple(fixed_args),
        allowed_flags=frozenset(flags),
        allow_positionals=positionals > 0,
        max_positionals=positionals,
        allow_env=frozenset(env),
        default_timeout_s=timeout,
        description=description,
    )


#: Phase 1 的默认白名单。新增命令必须在这里显式登记并说明用途。
DEFAULT_COMMANDS: tuple[CommandSpec, ...] = (
    _spec("verilator.version", "verilator", fixed_args=("--version",), timeout=30),
    _spec(
        "verilator.lint",
        "verilator",
        flags=("--lint-only", "-Wall", "-Wno-fatal", "-sv", "--timing"),
        positionals=16,
        timeout=120,
        description="仅做语法/风格检查，不产生仿真结论",
    ),
    _spec(
        "make.run",
        "make",
        flags=("-C", "-f", "-j", "-s", "-n"),
        positionals=16,
        timeout=1800,
        env=("SIM", "TOPLEVEL", "MODULE", "RANDOM_SEED", "COCOTB_TEST_FILTER"),
        description="执行 examples/*/Makefile 中登记的目标",
    ),
    _spec("make.version", "make", fixed_args=("--version",), timeout=30),
    _spec("cocotb.version", "cocotb-config", fixed_args=("--version",), timeout=30),
    _spec("cxx.version", "g++", fixed_args=("--version",), timeout=30),
    _spec(
        "coverage.line", "verilator_coverage",
        fixed_args=("--annotate-min", "1", "--filter-type", "line", "--write-info"),
        positionals=2,
    ),
    _spec(
        "coverage.toggle", "verilator_coverage",
        fixed_args=("--annotate-min", "1", "--filter-type", "toggle", "--write-info"),
        positionals=2,
    ),
    _spec("coverage.summary", "verilator_coverage",
          fixed_args=("--annotate-min", "1", "--report", "summary"), positionals=1),
    _spec("sby.version", "sby", fixed_args=("--version",), timeout=30),
    _spec("sby.task", "sby", positionals=1, timeout=3600,
          description="独立工作区中的固定形式任务，不允许覆盖目录"),
    _spec("z3.version", "z3", fixed_args=("--version",), timeout=30),
    _spec("yices.version", "yices-smt2", fixed_args=("--version",), timeout=30),
    _spec("boomer.version", "boomer", fixed_args=("--version",), timeout=30),
    _spec("boolector.version", "boolector", fixed_args=("--version",), timeout=30),
    _spec("bitwuzla.version", "bitwuzla", fixed_args=("--version",), timeout=30),
    _spec("yowasp.version", "yowasp-yosys", fixed_args=("-V",), timeout=60),
    _spec("yowasp.smtbmc", "yowasp-yosys-smtbmc", fixed_args=("-h",), timeout=60),
    _spec("klayout.version", "klayout", fixed_args=("-v",), timeout=30),
    _spec("netlistsvg.version", "node",
          fixed_args=("-p", "require('netlistsvg/package.json').version"), timeout=30),
    _spec("yosys.synth", "yosys", fixed_args=("-Q", "-T", "-l", "yosys.log", "-s"),
          positionals=1, timeout=3600, description="执行工作区中确定性生成的综合脚本"),
    _spec("yowasp.synth", "yowasp-yosys", fixed_args=("-Q", "-T", "-l", "yosys.log", "-s"),
          positionals=1, timeout=3600),
    _spec("netlistsvg.render", "netlistsvg", fixed_args=("-o", "schematic.svg"),
          positionals=1, timeout=120),
    _spec(
        "openroad.flow", "openroad",
        fixed_args=("-no_init", "-exit", "-threads", "1", "-log", "report_router.rpt"),
        positionals=1, timeout=7200,
    ),
    _spec("klayout.streamout", "klayout", fixed_args=("-b", "-r"), positionals=1, timeout=600),
    _spec("yosys.slang", "yosys",
          fixed_args=("-m", "slang", "-p", "help read_slang"), timeout=30),
    _spec(
        "sby.run",
        "sby",
        flags=("-f",),
        positionals=4,
        timeout=3600,
        description="执行 .sby 任务文件（Phase 9）",
    ),
    _spec("yosys.version", "yosys", fixed_args=("-V",), timeout=30),
    _spec(
        "yosys.run",
        "yosys",
        flags=("-p", "-q", "-s"),
        positionals=8,
        timeout=3600,
        description="执行综合/形式脚本（Phase 9/12）",
    ),
    _spec("openroad.version", "openroad", fixed_args=("-version",), timeout=30),
    _spec(
        "openroad.run",
        "openroad",
        flags=("-exit", "-no_init", "-threads"),
        positionals=4,
        timeout=7200,
        description="执行后端 Tcl 脚本（Phase 12，演示级）",
    ),
    _spec("docker.info", "docker", fixed_args=("info",), timeout=30),
)


class CommandRegistry:
    """白名单注册表 + argv 组装器。"""

    def __init__(self, specs: Iterable[CommandSpec] = DEFAULT_COMMANDS) -> None:
        self._specs: dict[str, CommandSpec] = {}
        for spec in specs:
            self.register(spec)

    def register(self, spec: CommandSpec) -> None:
        if spec.key in self._specs:
            raise ValueError(f"命令重复注册: {spec.key}")
        self._specs[spec.key] = spec

    def get(self, key: str) -> CommandSpec:
        spec = self._specs.get(key)
        if spec is None:
            raise CommandNotAllowedError("命令未登记在白名单中", key=key)
        return spec

    def keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    @property
    def specs(self) -> Mapping[str, CommandSpec]:
        return dict(self._specs)

    def build(
        self,
        key: str,
        *,
        flags: Sequence[str] = (),
        positionals: Sequence[str] = (),
        env: Mapping[str, str] | None = None,
    ) -> list[str]:
        """校验并组装 argv。任何不合规输入都抛 :class:`CommandNotAllowedError`。"""
        spec = self.get(key)
        for flag in flags:
            if flag not in spec.allowed_flags:
                raise CommandNotAllowedError("参数不在白名单内", key=key, flag=flag)
        if positionals and not spec.allow_positionals:
            raise CommandNotAllowedError("该命令不接受位置参数", key=key)
        if len(positionals) > spec.max_positionals:
            raise CommandNotAllowedError(
                "位置参数过多", key=key, given=len(positionals), limit=spec.max_positionals
            )
        for positional in positionals:
            self._validate_positional(spec, positional)
        if env:
            for env_key, env_value in env.items():
                if env_key not in spec.allow_env:
                    raise CommandNotAllowedError("环境变量不在白名单内", key=key, env=env_key)
                if any(ch in FORBIDDEN_CHARS for ch in str(env_value)):
                    raise CommandNotAllowedError(
                        "环境变量值包含被禁止的字符", key=key, env=env_key
                    )
        return [spec.executable, *spec.fixed_args, *flags, *positionals]

    @staticmethod
    def _validate_positional(spec: CommandSpec, positional: str) -> None:
        if not isinstance(positional, str) or not positional:
            raise CommandNotAllowedError("位置参数必须是非空字符串", key=spec.key)
        if len(positional) > MAX_POSITIONAL_LENGTH:
            raise CommandNotAllowedError("位置参数过长", key=spec.key)
        if positional.startswith("-"):
            raise CommandNotAllowedError(
                "位置参数不得以 '-' 开头（flag 必须走 flags 白名单）", key=spec.key, arg=positional
            )
        segments = [segment for segment in positional.replace("\\", "/").split("/") if segment]
        if ".." in segments:
            raise CommandNotAllowedError(
                "位置参数不得包含 '..' 路径段", key=spec.key, arg=positional
            )
        if any(ch in FORBIDDEN_CHARS for ch in positional):
            raise CommandNotAllowedError(
                "位置参数包含被禁止的 shell 元字符", key=spec.key, arg=positional
            )
        if not spec.positional_pattern.match(positional):
            raise CommandNotAllowedError("位置参数不符合允许的形态", key=spec.key, arg=positional)
