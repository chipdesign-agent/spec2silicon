"""Docker 沙箱（Phase 6）：真实探测、降级决策与 argv 包装。

边界（AGENTS.md）：

* 本模块只做「探测 + 构造外层 argv」，不含任何 EDA 业务逻辑；
* 外层进程仍由 :class:`~app.runtime.process.ProcessExecutor` 以 ``shell=False`` 启动（红线 5），
  内层 argv 是**已经过命令白名单校验**的产物，沙箱只是把它整体包进 ``docker run``；
* daemon 不可用、镜像未配置时**不得假装已隔离**：``effective`` 降级为 ``none``，
  原因写进 plan 并在 API ``/health`` 与运行记录里如实呈现（红线 2）；
* **默认 fail-closed**：任务输入不可信（API 提交、LLM 生成补丁）时必须有 Docker 隔离，
  拿不到就拒绝运行；只有在显式设置 ``EDA_ALLOW_UNSAFE_NONE=1`` 时才允许降级，
  此时 plan 标记 ``unsafe=True``，``/health`` 与运行记录都会带出来；
* 安全敏感场景可设 ``EDA_REQUIRE_DOCKER=1``：此时任何降级都直接
  :class:`~app.errors.IsolationUnavailableError`，绝不静默回落。

沙箱参数是**代码里的固定集合**（``--network=none``、``--cap-drop=ALL``、
``--security-opt=no-new-privileges``、pids/cpu/memory 上限），不接受调用方追加任意参数。
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from app.errors import ConfigurationError, IsolationUnavailableError, ToolNotInstalledError
from app.models.enums import IsolationMode, ToolStatus
from app.observability.logging import get_logger
from app.runtime.process import ProcessExecutor
from app.runtime.resources import resolve_resources

logger = get_logger("runtime.isolation")

#: 请求的隔离模式（none / docker）
ISOLATION_ENV = "EDA_ISOLATION"
#: 沙箱镜像（必须由使用者显式提供：镜像里的工具链与本项目无关，不能猜）
DOCKER_IMAGE_ENV = "EDA_DOCKER_IMAGE"
DOCKER_CPUS_ENV = "EDA_DOCKER_CPUS"
DOCKER_MEMORY_ENV = "EDA_DOCKER_MEMORY"
DOCKER_PIDS_ENV = "EDA_DOCKER_PIDS_LIMIT"
#: 置 1 时禁止降级：docker 不可用即失败
REQUIRE_DOCKER_ENV = "EDA_REQUIRE_DOCKER"
#: 置 1 时显式允许“不可信输入在无隔离环境下运行”（默认拒绝，属于知情降级）
ALLOW_UNSAFE_NONE_ENV = "EDA_ALLOW_UNSAFE_NONE"

DEFAULT_CPUS = "1.0"
DEFAULT_MEMORY = "2g"
DEFAULT_PIDS_LIMIT = 256

#: 源码只读挂载时，容器内仍必须可写的示例产物子目录（``sim_build`` 编译产物、``out`` 结果）
SANDBOX_WRITABLE_SUBDIRS = ("sim_build", "out")

#: 镜像引用白名单形态（name[:tag][@sha256:...]）；不允许空格与 shell 元字符
IMAGE_PATTERN = re.compile(
    r"^[a-z0-9][a-z0-9._/-]*(?::[A-Za-z0-9._-]{1,128})?(?:@sha256:[0-9a-f]{64})?$"
)
_SERVER_VERSION_PATTERN = re.compile(r"Server Version:\s*(\S+)")

#: ``docker info`` 输出里出现这些词即视为 daemon 不可用（含 WSL 集成未启用的情况）
_DAEMON_ERROR_HINTS = (
    "cannot connect",
    "is the docker daemon running",
    "error during connect",
    "could not be found",
    "permission denied",
    "docker.sock",
)


# --------------------------------------------------------------------------- 探测


@dataclass(frozen=True)
class DockerProbe:
    """一次真实 ``docker info`` 的结论（不伪造：只认进程输出）。"""

    status: ToolStatus
    detail: str = ""
    client_version: str = ""

    @property
    def usable(self) -> bool:
        return self.status is ToolStatus.OK

    def describe(self) -> dict[str, str]:
        return {
            "status": self.status.value,
            "detail": self.detail,
            "server_version": self.client_version,
        }


def _first_line(text: str, limit: int = 200) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:limit]
    return ""


def probe_docker(executor: ProcessExecutor, *, timeout_s: float = 30.0) -> DockerProbe:
    """真实执行 ``docker info``（白名单 ``docker.info``），按输出判定可用性。

    * CLI 不在 PATH → ``NOT_INSTALLED``；
    * 退出码非 0，或输出里出现 daemon 连接错误 → ``ERROR``（不当作可用）；
    * 退出码 0 且能解析出 ``Server Version:`` → ``OK``。
    """
    try:
        result = executor.run("docker.info", timeout_s=timeout_s)
    except ToolNotInstalledError as exc:
        return DockerProbe(status=ToolStatus.NOT_INSTALLED, detail=exc.message)

    text = result.combined_output
    detail = _first_line(text)
    if result.exit_code != 0 or result.timed_out:
        lowered = text.lower()
        if not any(hint in lowered for hint in _DAEMON_ERROR_HINTS):
            detail = detail or f"docker info 退出码 {result.exit_code}"
        return DockerProbe(status=ToolStatus.ERROR, detail=detail)

    match = _SERVER_VERSION_PATTERN.search(text)
    if match is None:
        return DockerProbe(
            status=ToolStatus.ERROR,
            detail="docker info 未报告 Server Version（不能确认 daemon 可用）",
        )
    version = match.group(1).strip()
    return DockerProbe(
        status=ToolStatus.OK,
        detail=f"Server Version {version}",
        client_version=version,
    )


# --------------------------------------------------------------------------- 计划


@dataclass(frozen=True)
class SandboxPlan:
    """隔离决策结果：``requested`` 是请求，``effective`` 是**真实**生效的模式。"""

    requested: IsolationMode
    effective: IsolationMode
    image: str = ""
    reason: str = ""
    probe: DockerProbe | None = None
    cpus: str = DEFAULT_CPUS
    memory: str = DEFAULT_MEMORY
    pids_limit: int = DEFAULT_PIDS_LIMIT
    #: 实际生效的资源档位（``small`` / ``medium`` / ``large`` / ``custom``）
    resource_profile: str = ""
    #: 档位解析出的内存（MiB）与本次运行的超时预算（秒），供运行记录保存
    memory_mib: int = 0
    timeout_s: int = 0
    #: 被全局/硬上限裁剪时记录来源（``global_limit`` / ``hard_limit``）
    clamped_by: tuple[str, ...] = ()
    #: 挂载根（必须包含所有执行器的 cwd）；``None`` 时退回「每次只挂 cwd」
    mount_root: Path | None = None
    #: 挂载根是否只读（源码只读，产物写到 ``writable``）
    read_only: bool = False
    #: 额外的可写挂载（容器内路径与宿主一致）
    writable: tuple[Path, ...] = ()
    #: 容器内 ``timeout`` 比宿主墙钟多出的宽限秒数（保证宿主先报 timed_out）
    timeout_grace_s: int = 5
    #: ``True`` 表示“不可信输入在无隔离环境下运行”（仅在显式开关下出现）
    unsafe: bool = False

    @property
    def sandboxed(self) -> bool:
        return self.effective is IsolationMode.DOCKER

    def clamp_timeout(self, requested_s: float) -> int:
        """把请求超时收敛到本次实际预算（至少 1 秒）。

        ``timeout_s`` 已是档位/全局/硬上限裁剪后的值；请求更小时取请求值，
        请求缺失或非正数时至少给 1 秒，不产生零预算。
        """
        requested = max(1, int(requested_s))
        if self.timeout_s <= 0:
            return requested
        return min(requested, self.timeout_s)

    def mark_unsafe(self) -> SandboxPlan:
        """标注“配置允许不可信输入无隔离运行”。

        仅在 ``/health`` 这类“描述配置风险”的场景使用：没有具体任务时无法判断
        ``untrusted``，但开关一旦打开就必须让外部看得见 ``unsafe=true``。
        """
        if self.sandboxed:
            return self
        return replace(self, unsafe=True)

    def with_mounts(
        self,
        *,
        root: Path | str,
        read_only: bool | None = None,
        writable: Sequence[Path | str] = (),
    ) -> SandboxPlan:
        """派生一个指定挂载布局的 plan（不影响隔离决策本身）。"""
        return replace(
            self,
            mount_root=Path(root).expanduser().resolve(),
            read_only=self.read_only if read_only is None else read_only,
            writable=tuple(Path(p).expanduser().resolve() for p in writable)
            if writable
            else self.writable,
        )

    def describe(self) -> dict[str, object]:
        return {
            "requested": self.requested.value,
            "effective": self.effective.value,
            "reason": self.reason,
            "unsafe": self.unsafe,
            "image": self.image or None,
            "limits": {
                "cpus": self.cpus,
                "memory": self.memory,
                "pids_limit": self.pids_limit,
            },
            "resources": {
                "profile": self.resource_profile or None,
                "memory_mib": self.memory_mib or None,
                "timeout_s": self.timeout_s or None,
                "clamped_by": list(self.clamped_by),
            },
            "mounts": None
            if not self.sandboxed
            else {
                "root": None if self.mount_root is None else str(self.mount_root),
                "read_only": self.read_only,
                "writable": [str(p) for p in self.writable],
            },
            "docker": None if self.probe is None else self.probe.describe(),
        }

    def wrap(
        self, argv: Sequence[str], cwd: Path, timeout_s: float | None = None
    ) -> list[str]:
        """把已过白名单的内层 argv 包成 ``docker run`` 外层 argv。

        挂载点与宿主路径**保持一致**（``src=dst=...``），这样 argv 里的绝对路径
        （例如 ``make -C /abs/examples/fifo``）在容器内无需改写。

        ``mount_root`` 是挂载边界：``cwd`` 必须在它内部（否则报错，不静默放宽）；
        根为只读时源码改不了，产物只能落到 ``writable`` 列表里的目录。

        ``timeout_s`` 非空时给内层命令套 ``timeout``：宿主杀掉 docker CLI 并不会停掉
        容器，靠容器内的 watchdog 自杀才能保证超时后进程真的结束。
        """
        if not self.sandboxed:
            return list(argv)
        if not self.image:
            raise ConfigurationError("沙箱镜像未配置，不能构造 docker run", env=DOCKER_IMAGE_ENV)
        work_dir = Path(cwd).resolve()
        root = Path(self.mount_root).resolve() if self.mount_root is not None else work_dir
        # cwd 必须落在挂载根或某个显式可写挂载内；工作区可位于仓库外（见 CDA_WORK_DIR）。
        allowed_roots = [root, *(p.resolve() for p in self.writable)]
        if not any(work_dir.is_relative_to(item) for item in allowed_roots):
            raise ConfigurationError(
                "执行器工作目录不在沙箱挂载根内（拒绝放宽挂载范围）",
                cwd=str(work_dir),
                mount_root=str(root),
            )
        for path in (root, work_dir, *self.writable):
            text = str(path)
            if "," in text:
                # --mount 用逗号分隔键值，路径含逗号会改变语义（宁可直接拒绝，不做字符串转义）
                raise ConfigurationError("挂载路径包含逗号，--mount 语义会被破坏", path=text)
            if any(ch.isspace() for ch in text):
                raise ConfigurationError("挂载路径包含空白字符", path=text)

        outer = [
            "docker",
            "run",
            "--rm",
            "--network=none",
            f"--cpus={self.cpus}",
            f"--memory={self.memory}",
            f"--pids-limit={self.pids_limit}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--mount=type=bind,src={root},dst={root}{',readonly' if self.read_only else ''}",
        ]
        for extra in self.writable:
            outer.append(f"--mount=type=bind,src={extra},dst={extra}")
        outer.append(f"--workdir={work_dir}")
        if hasattr(os, "getuid"):  # pragma: no cover - Windows 没有 getuid
            outer.append(f"--user={os.getuid()}:{os.getgid()}")
        outer.append(self.image)
        inner = list(argv)
        if timeout_s is not None and inner:
            budget = max(1, int(timeout_s) + self.timeout_grace_s)
            inner = ["timeout", "--signal=KILL", f"{budget}s", *inner]
        outer.extend(inner)
        return outer


def _plan(
    requested: IsolationMode,
    *,
    effective: IsolationMode = IsolationMode.NONE,
    reason: str,
    image: str = "",
    probe: DockerProbe | None = None,
    unsafe: bool = False,
    env: Mapping[str, str],
) -> SandboxPlan:
    limits = resolve_resources(env)
    return SandboxPlan(
        requested=requested,
        effective=effective,
        image=image,
        reason=reason,
        probe=probe,
        unsafe=unsafe,
        cpus=limits.cpus_text,
        memory=limits.memory_text,
        pids_limit=limits.pids_limit,
        resource_profile=limits.profile,
        memory_mib=limits.memory_mib,
        timeout_s=limits.timeout_s,
        clamped_by=limits.clamped_by,
    )


def requested_isolation(env: Mapping[str, str] | None = None) -> IsolationMode:
    """解析 ``EDA_ISOLATION``；空值按 ``none``，非法值直接报配置错误（不猜）。"""
    source = os.environ if env is None else env
    raw = (source.get(ISOLATION_ENV) or "").strip().lower()
    if not raw:
        return IsolationMode.NONE
    try:
        return IsolationMode(raw)
    except ValueError as exc:
        raise ConfigurationError(
            "EDA_ISOLATION 只允许 none / docker", value=raw, env=ISOLATION_ENV
        ) from exc


def _bool_env(key: str, env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    raw = (source.get(key) or "").strip().lower()
    if not raw:
        return False
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(
        f"{key} 只接受布尔值（1/0、true/false）", value=raw, env=key
    )


def require_docker(env: Mapping[str, str] | None = None) -> bool:
    return _bool_env(REQUIRE_DOCKER_ENV, env)


def allow_unsafe_none(env: Mapping[str, str] | None = None) -> bool:
    """是否允许“不可信输入在无隔离环境下运行”（知情降级，默认拒绝）。"""
    return _bool_env(ALLOW_UNSAFE_NONE_ENV, env)


def _image(env: Mapping[str, str]) -> str:
    raw = (env.get(DOCKER_IMAGE_ENV) or "").strip()
    if not raw:
        return ""
    if not IMAGE_PATTERN.match(raw):
        raise ConfigurationError(
            "EDA_DOCKER_IMAGE 不是合法的镜像引用（name[:tag][@sha256:...]）",
            env=DOCKER_IMAGE_ENV,
        )
    return raw


def _cpus(env: Mapping[str, str]) -> str:
    """兼容旧入口：返回档位解析后的 cpus 文本（含全局/硬上限）。"""

    return resolve_resources(env).cpus_text


def _memory(env: Mapping[str, str]) -> str:
    return resolve_resources(env).memory_text


def _pids_limit(env: Mapping[str, str]) -> int:
    return resolve_resources(env).pids_limit


def resolve_sandbox(
    executor: ProcessExecutor | None,
    *,
    requested: IsolationMode | None = None,
    env: Mapping[str, str] | None = None,
    require: bool | None = None,
    probe: DockerProbe | None = None,
    untrusted: bool = False,
) -> SandboxPlan:
    """决定本次运行**实际**使用的隔离模式。

    ``requested=docker`` 时依次检查：镜像配置 → daemon 探测。任一项不满足即降级为
    ``none`` 并记录原因；``require=True``（默认取 ``EDA_REQUIRE_DOCKER``）时改为抛
    :class:`IsolationUnavailableError`——安全敏感场景不允许静默失去隔离。

    ``untrusted=True`` 表示输入不可信（API 提交、LLM 生成的补丁/测试），此时**默认
    fail-closed**：只要最终拿不到 Docker 隔离就拒绝运行，而不是降级为 ``none``。
    只有显式设置 ``EDA_ALLOW_UNSAFE_NONE=1``（知情降级）才放行，并在
    :class:`SandboxPlan` 上置 ``unsafe=True``，让 ``/health`` 与运行记录都能看见。

    ``probe`` 可传入已探测结果（``/health`` 复用缓存，避免每次探活重复执行 ``docker info``）。
    """
    source = os.environ if env is None else env
    mode = requested if requested is not None else requested_isolation(source)
    strict = require_docker(source) if require is None else require
    unsafe_allowed = allow_unsafe_none(source)
    unsafe_hint = (
        f"仅在明确接受风险时设置 {ALLOW_UNSAFE_NONE_ENV}=1"
        "（运行记录与 /health 会标注 unsafe=true）"
    )

    if mode is IsolationMode.NONE:
        reason = "请求为 none：以当前用户身份在本机受限执行"
        if untrusted:
            if not unsafe_allowed:
                raise IsolationUnavailableError(
                    "任务输入不可信，但隔离模式请求为 none：默认拒绝在无隔离环境下运行",
                    reason=reason,
                    hint=unsafe_hint,
                )
            logger.warning(
                "untrusted input runs without isolation",
                extra={"reason": reason, "unsafe": True},
            )
            return _plan(
                mode, reason=f"{reason}（unsafe：不可信输入无隔离运行）", unsafe=True, env=source
            )
        return _plan(mode, reason=reason, env=source)

    def _fallback(reason: str, probe: DockerProbe | None = None) -> SandboxPlan:
        if strict:
            raise IsolationUnavailableError(
                "要求 Docker 隔离但不可用（EDA_REQUIRE_DOCKER 已开启，拒绝降级）",
                reason=reason,
            )
        if untrusted and not unsafe_allowed:
            raise IsolationUnavailableError(
                "任务输入不可信，必须有 Docker 隔离；当前无法隔离，拒绝降级为 none",
                reason=reason,
                hint=unsafe_hint,
            )
        logger.warning(
            "sandbox degraded to none", extra={"reason": reason, "untrusted": untrusted}
        )
        plan_reason = reason if not untrusted else f"{reason}（unsafe：不可信输入无隔离运行）"
        return _plan(
            mode, reason=plan_reason, probe=probe, unsafe=untrusted, env=source
        )

    image = _image(source)
    if not image:
        return _fallback(f"{DOCKER_IMAGE_ENV} 未配置：没有可信的沙箱镜像，不得假装已隔离")
    if probe is None and executor is None:
        return _fallback("未提供进程执行器，无法探测 docker daemon")

    detected = probe if probe is not None else probe_docker(executor)  # type: ignore[arg-type]
    if detected.status is ToolStatus.NOT_INSTALLED:
        return _fallback("docker CLI 不在 PATH 中", detected)
    if not detected.usable:
        detail = detected.detail or "docker info 失败"
        return _fallback(f"docker daemon 不可用：{detail}", detected)

    return _plan(
        mode,
        effective=IsolationMode.DOCKER,
        reason=f"daemon 可用（{detected.detail}），仿真在容器内以 --network=none 执行",
        image=image,
        probe=detected,
        env=source,
    )


#: 沙箱固定参数（测试与文档引用）：调用方无法追加或覆盖
SANDBOX_FIXED_FLAGS: tuple[str, ...] = (
    "--rm",
    "--network=none",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
)


def sandbox_mount_plan(
    plan: SandboxPlan,
    *,
    repo_root: Path | str,
    example_dir: Path | str,
    read_only: bool = True,
) -> SandboxPlan:
    """把隔离决策落成真实挂载布局：仓库根为挂载根，示例产物目录单独可写。

    ``read_only=True``（生产默认）时整个仓库根只读：容器改不了 RTL、测试台、Makefile、Spec，
    只能写 ``sim_build`` / ``out``；``read_only=False`` 是 Phase 6 的旧行为（整棵仓库根可写），
    仅用于对比取证。
    """
    if not plan.sandboxed:
        return plan
    writable = (
        tuple(Path(example_dir).expanduser().resolve() / name for name in SANDBOX_WRITABLE_SUBDIRS)
        if read_only
        else ()
    )
    return plan.with_mounts(root=repo_root, read_only=read_only, writable=writable)


def ensure_writable_mounts(plan: SandboxPlan) -> None:
    """预建可写挂载点（bind 挂载的源必须已存在，否则 docker 直接拒绝启动）。"""
    for path in plan.writable:
        path.mkdir(parents=True, exist_ok=True)


def install_sandbox(executor: ProcessExecutor, plan: SandboxPlan) -> ProcessExecutor:
    """把 plan 装到执行器上；``effective=none`` 时原样返回（不额外包一层）。"""
    if not plan.sandboxed:
        return executor
    return executor.with_argv_wrapper(plan.wrap)


def eda_executor(*, env: Mapping[str, str] | None = None,
                 trusted: bool = False) -> tuple[ProcessExecutor, SandboxPlan]:
    """新 EDA CLI 共用装配：默认 Docker，仓库只读，每次运行单独开放 scratch。"""
    from app.runtime.env import with_eda_on_path
    from app.runtime.workspace import repository_root

    source = dict(os.environ if env is None else env)
    source.setdefault(ISOLATION_ENV, "docker")
    base = ProcessExecutor(base_env=with_eda_on_path(source), default_cwd=repository_root())
    plan = resolve_sandbox(base, env=source, untrusted=not trusted)
    if not plan.sandboxed and (not trusted or require_docker(source)):
        raise IsolationUnavailableError("此入口不允许不可信输入无隔离执行")
    if plan.sandboxed and os.name == "nt":
        raise ConfigurationError("当前同路径 Linux bind 策略须从 WSL/Linux 调用；不静默降级")
    plan = plan.with_mounts(root=repository_root(), read_only=True)
    return install_sandbox(base, plan), plan
