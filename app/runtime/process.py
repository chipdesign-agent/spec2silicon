"""进程执行器（红线 5：禁止 ``shell=True``）。

约束：
* 只能通过 :class:`~app.runtime.whitelist.CommandRegistry` 的 key 发起进程；
* argv 为参数数组，``shell=False`` 固定写死；
* 环境变量按命令白名单过滤，默认只透传 PATH/HOME/LANG/LC_ALL/TMPDIR；
* 返回 :class:`~app.models.execution.ExecutionResult`，**不把退出码当作仿真结论**。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from app.errors import CommandNotAllowedError, ConfigurationError, ToolNotInstalledError
from app.models.execution import ExecutionResult
from app.observability.logging import get_logger
from app.runtime.whitelist import CommandRegistry, CommandSpec

logger = get_logger("runtime.process")

#: 默认透传的环境变量（白名单之外的变量一律不传，避免泄漏 Key）
PASSTHROUGH_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT")

DEFAULT_MAX_OUTPUT_BYTES = 256 * 1024
TIMEOUT_EXIT_CODE = 124

#: 外层包装：把"已过白名单的内层 argv"变成外层 argv（Phase 6 的 docker run）。
#: 第三个参数是本次执行的墙钟上限（``None`` 表示不设）；沙箱据此让容器在超时后自杀，
#: 因为宿主杀掉 docker CLI 并不会停掉容器内的进程。
#: 返回值的第一个元素会重新按 PATH 解析，仍要求是裸命令名。
ArgvWrapper = Callable[[Sequence[str], Path, float | None], Sequence[str]]


class ProcessExecutor:
    """白名单驱动的子进程执行器。"""

    def __init__(
        self,
        registry: CommandRegistry | None = None,
        *,
        base_env: Mapping[str, str] | None = None,
        default_cwd: Path | str | None = None,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
        argv_wrapper: ArgvWrapper | None = None,
    ) -> None:
        self._registry = registry or CommandRegistry()
        source_env = dict(base_env if base_env is not None else os.environ)
        self._base_env = {
            key: value for key, value in source_env.items() if key in PASSTHROUGH_ENV
        }
        self._max_output_bytes = max_output_bytes
        self._argv_wrapper = argv_wrapper
        self._cwd = Path(default_cwd).expanduser() if default_cwd is not None else Path.cwd()
        if not self._cwd.is_dir():
            raise ConfigurationError("工作目录不存在", cwd=str(self._cwd))

    @property
    def registry(self) -> CommandRegistry:
        return self._registry

    @property
    def cwd(self) -> Path:
        return self._cwd

    def with_cwd(self, cwd: Path | str) -> ProcessExecutor:
        clone = object.__new__(type(self))
        clone._registry = self._registry
        clone._base_env = dict(self._base_env)
        clone._max_output_bytes = self._max_output_bytes
        clone._argv_wrapper = self._argv_wrapper
        clone._cwd = Path(cwd).expanduser()
        if not clone._cwd.is_dir():
            raise ConfigurationError("工作目录不存在", cwd=str(clone._cwd))
        return clone

    def with_argv_wrapper(self, wrapper: ArgvWrapper | None) -> ProcessExecutor:
        """返回装了外层包装的副本（原实例不变）；用于把已校验的 argv 包进沙箱。"""
        clone = object.__new__(type(self))
        clone._registry = self._registry
        clone._base_env = dict(self._base_env)
        clone._max_output_bytes = self._max_output_bytes
        clone._argv_wrapper = wrapper
        clone._cwd = self._cwd
        return clone

    def for_workspace(self, path: Path) -> ProcessExecutor:
        """仅向本次工作区授予写权限；旧示例目录不再可写。"""
        from dataclasses import replace

        from app.runtime.isolation import SandboxPlan
        from app.runtime.workspace import scratch_root

        workspace = path.resolve()
        if workspace.parent != scratch_root().resolve():
            raise ConfigurationError("运行目录必须是 scratch 的直接子目录")
        if not self.sandboxed:
            return self.with_cwd(workspace)
        plan = getattr(self._argv_wrapper, "__self__", None)
        if not isinstance(plan, SandboxPlan) or plan.mount_root is None:
            raise ConfigurationError("沙箱包装器不支持工作区级挂载，拒绝降级")
        if not workspace.is_relative_to(plan.mount_root.resolve()):
            raise ConfigurationError("工作区超出沙箱根")
        scoped = replace(plan, read_only=True, writable=(workspace,))
        return self.with_argv_wrapper(scoped.wrap).with_cwd(workspace)

    @property
    def sandbox_image(self) -> str:
        plan = getattr(self._argv_wrapper, "__self__", None)
        return str(getattr(plan, "image", ""))

    @property
    def sandboxed(self) -> bool:
        return self._argv_wrapper is not None

    # ------------------------------------------------------------------ 探测

    def resolve_executable(self, key: str) -> str:
        """把白名单命令解析成绝对路径；找不到即 NOT_INSTALLED。"""
        spec = self._registry.get(key)
        path = shutil.which(spec.executable, path=self._permitted_env().get("PATH"))
        if not path:
            raise ToolNotInstalledError(
                "可执行文件不在 PATH 中", tool=spec.executable, command_key=key
            )
        return path

    def is_available(self, key: str) -> bool:
        try:
            self.resolve_executable(key)
        except ToolNotInstalledError:
            return False
        return True

    # ------------------------------------------------------------------ 执行

    def run(
        self,
        key: str,
        *,
        flags: Sequence[str] = (),
        positionals: Sequence[str] = (),
        env: Mapping[str, str] | None = None,
        cwd: Path | str | None = None,
        timeout_s: float | None = None,
    ) -> ExecutionResult:
        spec = self._registry.get(key)
        argv = self._registry.build(key, flags=flags, positionals=positionals, env=env)

        work_dir = Path(cwd).expanduser() if cwd is not None else self._cwd
        if not work_dir.is_dir():
            raise ConfigurationError("工作目录不存在", cwd=str(work_dir), command_key=key)

        effective_timeout = timeout_s if timeout_s is not None else spec.default_timeout_s

        if self._argv_wrapper is not None:
            argv = list(self._argv_wrapper(argv, work_dir, effective_timeout))
            if not argv:
                raise ConfigurationError("外层 argv 为空", command_key=key)
            if "/" in argv[0] or "\\" in argv[0]:
                raise ConfigurationError(
                    "包装后的可执行文件必须是裸命令名（由 PATH 解析）",
                    command_key=key,
                    executable=argv[0],
                )

        resolved = self._resolve_or_raise(argv[0], key)
        argv[0] = resolved

        process_env = self._compose_env(spec, env)

        logger.info(
            "exec start",
            extra={
                "command_key": key,
                "argv": argv,
                "cwd": str(work_dir),
                "sandboxed": self.sandboxed,
            },
        )
        started = time.monotonic()
        try:
            completed = subprocess.run(  # noqa: S603 - argv 已过白名单，shell=False
                argv,
                cwd=str(work_dir),
                env=process_env,
                shell=False,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=effective_timeout,
                check=False,
            )
            duration = time.monotonic() - started
            stdout, stdout_cut = self._truncate(completed.stdout or "")
            stderr, stderr_cut = self._truncate(completed.stderr or "")
            result = ExecutionResult(
                command_key=key,
                argv=tuple(argv),
                exit_code=completed.returncode,
                stdout=stdout,
                stderr=stderr,
                duration_s=duration,
                timed_out=False,
                stdout_truncated=stdout_cut[0],
                stderr_truncated=stderr_cut[0],
                truncated_bytes=stdout_cut[1] + stderr_cut[1],
                cwd=str(work_dir),
            )
        except subprocess.TimeoutExpired as exc:
            duration = time.monotonic() - started
            stdout, stdout_cut = self._truncate(_as_text(exc.stdout))
            stderr, stderr_cut = self._truncate(_as_text(exc.stderr))
            result = ExecutionResult(
                command_key=key,
                argv=tuple(argv),
                exit_code=TIMEOUT_EXIT_CODE,
                stdout=stdout,
                stderr=(stderr + f"\n[timeout] 超过 {effective_timeout:.0f}s 被终止").strip(),
                duration_s=duration,
                timed_out=True,
                stdout_truncated=stdout_cut[0],
                stderr_truncated=stderr_cut[0],
                truncated_bytes=stdout_cut[1] + stderr_cut[1],
                cwd=str(work_dir),
            )
        logger.info(
            "exec end",
            extra={
                "command_key": key,
                "exit_code": result.exit_code,
                "timed_out": result.timed_out,
                "duration_s": round(result.duration_s, 3),
            },
        )
        return result

    # ------------------------------------------------------------------ 内部

    def _resolve_or_raise(self, executable: str, key: str) -> str:
        path = shutil.which(executable, path=self._permitted_env().get("PATH"))
        if not path:
            raise ToolNotInstalledError(
                "可执行文件不在 PATH 中", tool=executable, command_key=key
            )
        return path

    def _permitted_env(self) -> dict[str, str]:
        return dict(self._base_env)

    def _compose_env(
        self, spec: CommandSpec, extra: Mapping[str, str] | None
    ) -> dict[str, str]:
        env = self._permitted_env()
        if extra:
            for env_key, env_value in extra.items():
                if env_key not in spec.allow_env:
                    raise CommandNotAllowedError(
                        "环境变量不在白名单内", key=spec.key, env=env_key
                    )
                env[env_key] = str(env_value)
        return env

    def _truncate(self, text: str) -> tuple[str, tuple[bool, int]]:
        encoded = text.encode("utf-8", errors="replace")
        if len(encoded) <= self._max_output_bytes:
            return text, (False, 0)
        kept = encoded[: self._max_output_bytes].decode("utf-8", errors="replace")
        return kept, (True, len(encoded) - self._max_output_bytes)


def _as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)
