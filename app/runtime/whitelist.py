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

# 新工程入口只允许固定配方变量；不开放 Make 的任意变量或自由 flags。
BUNDLE_SIM_PATTERN = re.compile(
    r"^(?:[A-Za-z0-9._/:-]+/simulation\.mk|"
    r"(?:RTL|REPO_ROOT|SIM_BUILD|ASSERTIONS|VERIF_DIR|CDA_RUN_CONFIG|CDA_PROFILE_MK)=[A-Za-z0-9._/:-]+|"
    r"CDA_(?:SOURCE|INCLUDE)_(?:[0-9]|[12][0-9]|3[01])=[A-Za-z0-9._/:-]+|"
    r"(?:COCOTB_TOPLEVEL|TEST_MODULE)=[A-Za-z_][A-Za-z0-9_]*|"
    r"TRACE_FORMAT=(?:none|vcd|fst)|CDA_COVERAGE=[01]|WAVES=1|"
    r"CDA_TEST_VISIBILITY=(?:visible|hidden)|(?:FIFO_SEED|COCOTB_RANDOM_SEED)=[0-9]+|"
    r"CDA_PARAM_(?:DATA_WIDTH|DEPTH|BIT_CYCLES)=[0-9]+)$"
)


#: ORFS make 位置参数：只允许 ORFS 安装目录内的路径、两个固定变量赋值、
#: 以及固定阶段目标。不接受任意 target，也不接受安装目录之外的路径。
#: ``..`` 由 :meth:`CommandRegistry._validate_positional` 单独拦截。
ORFS_FLOW_PATTERN = re.compile(
    r"^(?:(?:DESIGN_CONFIG|WORK_HOME)=[A-Za-z0-9._/-]+|"
    r"/OpenROAD-flow-scripts(?:/[A-Za-z0-9._-]+)*|"
    r"synth|floorplan|place|cts|route|finish)$"
)

#: 在执行位置核对 ORFS 组件用的路径：只允许安装目录内的固定布局。
#: 沙箱模式下 ORFS 只存在于镜像里，宿主侧看不到，必须进容器判定。
ORFS_TOOL_PATTERN = re.compile(r"^/OpenROAD-flow-scripts(?:/[A-Za-z0-9._-]+)+$")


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
    #: 是否允许以“脱离式”启动（长驻进程，不等待退出）。
    #: 只有本字段为 True 的命令才能走 :meth:`ProcessExecutor.spawn_detached`。
    #: 当前没有命令开启它：唯一的使用者（GTKWave 查看器）已删除，保留机制供后续
    #: 明确需要长驻进程时复用。
    detachable: bool = False
    #: 带动态值的 flag（如 ``--mount=src=...``）必须逐个匹配这里的 pattern；
    #: 与 ``allowed_flags`` 是“或”关系，用于受管容器这类参数无法枚举的命令。
    allowed_flag_patterns: tuple[re.Pattern[str], ...] = ()
    #: 位置参数是否允许以 ``-`` 开头。仅对“镜像之后的容器内命令 argv”开启：
    #: docker 在 IMAGE 之后不再解析选项，这些参数属于容器内程序。
    allow_dash_positionals: bool = False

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


#: 容器内命令 argv（已经过内层白名单）：允许 dash、等号、冒号等，仍禁 shell 元字符。
CONTAINER_ARG_PATTERN = re.compile(r"^[A-Za-z0-9._/+,=:@-]+$")

#: 受管容器的动态 flag：只允许固定几类，不存在 ``--privileged`` / ``--net=host`` 等入口。
CONTAINER_FLAG_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^--mount=type=bind,src=/[A-Za-z0-9._+/-]+,dst=/[A-Za-z0-9._+/-]+(?:,readonly)?$"
    ),
    re.compile(r"^--cpus=\d{1,2}(?:\.\d{1,2})?$"),
    re.compile(r"^--memory=\d{1,5}[mMgG]$"),
    re.compile(r"^--memory-swap=\d{1,5}[mMgG]$"),
    re.compile(r"^--pids-limit=\d{1,5}$"),
    re.compile(r"^--user=\d{1,6}:\d{1,6}$"),
    re.compile(r"^--workdir=/[A-Za-z0-9._+/-]+$"),
    re.compile(r"^--name=cda-[A-Za-z0-9._-]{1,60}$"),
    re.compile(r"^--label=cda\.[a-z0-9_]+=[A-Za-z0-9._/:@+ -]{0,160}$"),
    re.compile(r"^--security-opt=seccomp=/[A-Za-z0-9._+/-]+$"),
)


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
    detachable: bool = False,
    positional_pattern: re.Pattern[str] = DEFAULT_POSITIONAL_PATTERN,
    flag_patterns: Iterable[re.Pattern[str]] = (),
    dash_positionals: bool = False,
) -> CommandSpec:
    return CommandSpec(
        key=key,
        executable=executable,
        fixed_args=tuple(fixed_args),
        allowed_flags=frozenset(flags),
        allow_positionals=positionals > 0,
        positional_pattern=positional_pattern,
        max_positionals=positionals,
        allow_env=frozenset(env),
        default_timeout_s=timeout,
        description=description,
        detachable=detachable,
        allowed_flag_patterns=tuple(flag_patterns),
        allow_dash_positionals=dash_positionals,
    )


#: Phase 1 的默认白名单。新增命令必须在这里显式登记并说明用途。
DEFAULT_COMMANDS: tuple[CommandSpec, ...] = (
    _spec("verilator.version", "verilator", fixed_args=("--version",), timeout=30),
    _spec(
        "iverilog.version",
        "iverilog",
        fixed_args=("-V",),
        timeout=30,
        description="Icarus Verilog 本机可用性探测（Simulator Profile 能力判定，不执行仿真）",
    ),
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
    _spec(
        "verilator.bundle_lint", "verilator",
        fixed_args=("--lint-only", "-Wall", "-Wno-fatal", "-sv", "--timing", "-f"),
        positionals=1, timeout=120,
        description="只读取确定性生成的工程响应文件，结果不代表仿真通过",
    ),
    _spec(
        "make.bundle_sim", "make", fixed_args=("-f",),
        positionals=85, timeout=1800, positional_pattern=BUNDLE_SIM_PATTERN,
        description="编号source/include及登记参数驱动固定仿真配方",
    ),
    _spec("make.version", "make", fixed_args=("--version",), timeout=30),
    _spec("cocotb.version", "cocotb-config", fixed_args=("--version",), timeout=30),
    _spec("cxx.version", "g++", fixed_args=("--version",), timeout=30),
    _spec(
        "cxx.triplet.version", "x86_64-conda-linux-gnu-g++",
        fixed_args=("--version",), timeout=30,
        description="conda 工具链无 g++ 别名时的编译器回退（BLOCKER-006）",
    ),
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
    # sv-elab（原 yosys-slang）自 Yosys v0.67 起静态内置于 yosys，`-m slang` 只在更早的插件式
    # 发行版上有效：内置形态里不存在 slang.so，`-m slang` 会以 rc=1 直接失败（2026-12-13 实测）。
    # 探测只要求 read_slang 前端可用，因此不加载插件、只要帮助文本；-Q/-T 去掉版本与耗时横幅。
    _spec("yosys.slang", "yosys",
          fixed_args=("-Q", "-T", "-p", "help read_slang"), timeout=30),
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
    # ---- ORFS（Phase 12）：只允许固定阶段目标 + 两个固定变量；PDK 由平台目录提供。
    # 用 ``make -C <orfs_flow_dir>`` 而不是 cwd，避免沙箱 wrapper 校验 work_dir 时
    # 因 ORFS 目录不在挂载根内而拒绝。
    # OPENROAD_EXE/YOSYS_EXE 只在宿主模式生效：沙箱 wrapper 不透传 ``-e``，容器内靠
    # ORFS ``variables.mk`` 的 ``?=$(FLOW_HOME)/../tools/install/...`` 默认值（与
    # ``orfs_tool_paths`` 同一布局）。组件存在性一律由 ``orfs.tool_probe`` 在执行位置
    # 判定，不走 PATH 探测（镜像里 yosys/openroad 确实不在 PATH）。
    _spec(
        "orfs.flow",
        "make",
        flags=("-C",),
        positionals=4,
        positional_pattern=ORFS_FLOW_PATTERN,
        timeout=7200,
        env=("OPENROAD_EXE", "YOSYS_EXE"),
        description="驱动 ORFS make 固定阶段（Phase 12，演示级，非签核）",
    ),
    # ---- ORFS 组件探测：只能在沙箱模式下使用（外层 argv[0] 是 docker，容器内解析 test）。
    # 宿主模式直接用本地文件系统判定，不走这条命令。
    _spec(
        "orfs.tool_probe",
        "test",
        flags=("-f", "-d"),
        positionals=1,
        positional_pattern=ORFS_TOOL_PATTERN,
        timeout=60,
        description="在执行位置（容器内）核对 ORFS 工具文件/flow 目录是否存在",
    ),
    # ---- 商业综合器探测（只登记版本命令，不授予执行权限；能力来自 discovery + 管理员批准）
    _spec("dc.version", "dc_shell", fixed_args=("-version",), timeout=30,
          description="Design Compiler 版本探测（商业，需许可证）"),
    _spec("genus.version", "genus", fixed_args=("-version",), timeout=30,
          description="Cadence Genus 版本探测（商业，需许可证）"),
    _spec("vivado.version", "vivado", fixed_args=("-version",), timeout=30,
          description="Xilinx Vivado 版本探测（商业，需许可证）"),
    _spec("docker.info", "docker", fixed_args=("info",), timeout=30),
    _spec("docker.memory", "docker", fixed_args=("exec",), positionals=1,
          positional_pattern=re.compile(r"^[0-9a-f]{64}$"), timeout=2,
          description="Read fixed cgroup v2 counters from one identified container"),
    _spec("docker.resource_events", "docker",
          fixed_args=("events", "--filter=type=container", "--filter=event=oom", "--filter=event=kill",
                      "--format={{.Actor.ID}} {{.Action}}"), timeout=3,
          flag_patterns=(re.compile(r"^--filter=container=[0-9a-f]{64}$"),
                         re.compile(r"^--(?:since|until)=[0-9]{10}\.[0-9]{9}$"))),
    # ---- 受管容器（C 批）：只给 controller 使用；旧 ``docker run --rm`` 路径保持不变。
    _spec(
        "docker.image_inspect",
        "docker",
        fixed_args=("image", "inspect"),
        positionals=4,
        timeout=60,
        description="读取镜像 Id/RepoDigests，用于固定 digest 复现",
    ),
    _spec(
        "docker.pull",
        "docker",
        fixed_args=("pull",),
        positionals=1,
        timeout=120,
        description="预热/拉取批准镜像；仅网络型故障允许一次有界重试",
    ),
    _spec(
        "docker.create",
        "docker",
        fixed_args=(
            "create",
            "--read-only",
            "--network=none",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--tmpfs=/tmp:rw,noexec,nosuid,size=64m",
        ),
        positionals=64,
        positional_pattern=CONTAINER_ARG_PATTERN,
        flag_patterns=CONTAINER_FLAG_PATTERNS,
        dash_positionals=True,
        timeout=120,
        description="创建受管 execution 容器（不自动 --rm）",
    ),
    _spec("docker.start", "docker", fixed_args=("start",), positionals=1, timeout=60),
    _spec("docker.wait", "docker", fixed_args=("wait",), positionals=1, timeout=3660),
    _spec(
        "docker.stop",
        "docker",
        fixed_args=("stop", "--time=10"),
        positionals=1,
        timeout=60,
        description="先 TERM，10s 后由 daemon KILL",
    ),
    _spec(
        "docker.kill",
        "docker",
        fixed_args=("kill", "--signal=KILL"),
        positionals=1,
        timeout=30,
    ),
    _spec(
        "docker.rm",
        "docker",
        fixed_args=("rm",),
        # ``-v`` 删除容器的匿名卷；否则 scratch 容器每跑一次就留一份数据卷。
        flags=("-v",),
        positionals=1,
        timeout=60,
    ),
    _spec(
        "docker.inspect",
        "docker",
        fixed_args=("inspect", "--type=container"),
        positionals=8,
        timeout=30,
    ),
    _spec(
        "docker.ps_managed",
        "docker",
        fixed_args=(
            "ps",
            "-a",
            "--quiet",
            "--no-trunc",
            "--filter=label=cda.managed=1",
        ),
        timeout=30,
        description="只列受管容器，禁止全局 prune",
    ),
    _spec(
        "docker.stats",
        "docker",
        fixed_args=("stats", "--no-stream", "--format=json"),
        positionals=4,
        timeout=30,
    ),
    _spec(
        "docker.logs",
        "docker",
        fixed_args=("logs", "--timestamps", "--tail=5000"),
        positionals=1,
        timeout=60,
    ),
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

        def _flag_allowed(flag: str) -> bool:
            if flag in spec.allowed_flags:
                return True
            return any(pattern.match(flag) for pattern in spec.allowed_flag_patterns)

        for flag in flags:
            if not _flag_allowed(flag):
                raise CommandNotAllowedError("参数不在白名单内", key=key, flag=flag)
        if positionals and not spec.allow_positionals:
            raise CommandNotAllowedError("该命令不接受位置参数", key=key)
        if len(positionals) > spec.max_positionals:
            raise CommandNotAllowedError(
                "位置参数过多", key=key, given=len(positionals), limit=spec.max_positionals
            )
        for index, positional in enumerate(positionals):
            self._validate_positional(spec, positional, index)
        if env:
            for env_key, env_value in env.items():
                if env_key not in spec.allow_env:
                    raise CommandNotAllowedError("环境变量不在白名单内", key=key, env=env_key)
                if any(ch in FORBIDDEN_CHARS for ch in str(env_value)):
                    raise CommandNotAllowedError(
                        "环境变量值包含被禁止的字符", key=key, env=env_key
                    )
        argv = [spec.executable, *spec.fixed_args, *flags, *positionals]
        if key == "docker.memory":
            if len(positionals) != 1:
                raise CommandNotAllowedError("Missing container ID", key=key)
            # No caller-controlled command, file name, shell or user override.
            argv.extend(["/bin/cat", *("/sys/fs/cgroup/" + name for name in (
                "memory.current", "memory.max", "memory.events", "memory.pressure",
                "cpu.stat", "memory.swap.current", "memory.peak",
            ))])
        if key == "docker.resource_events" and (
            len(flags) != 3 or not all(any(f.startswith(p) for f in flags)
                                       for p in ("--filter=container=", "--since=", "--until="))
        ):
            raise CommandNotAllowedError("Resource events require a bounded container filter", key=key)
        return argv

    @staticmethod
    def _validate_positional(spec: CommandSpec, positional: str, index: int = 0) -> None:
        if not isinstance(positional, str) or not positional:
            raise CommandNotAllowedError("位置参数必须是非空字符串", key=spec.key)
        if len(positional) > MAX_POSITIONAL_LENGTH:
            raise CommandNotAllowedError("位置参数过长", key=spec.key)
        if positional.startswith("-") and not (spec.allow_dash_positionals and index > 0):
            # 仅镜像之后的容器内 argv 允许 dash；第一个位置（镜像）必须仍是普通引用。
            raise CommandNotAllowedError(
                    "位置参数不得以 '-' 开头（flag 必须走 flags 白名单）",
                    key=spec.key,
                    arg=positional,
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
