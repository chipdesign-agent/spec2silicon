"""v2 入口共用的隔离装配：探测、决策与可写挂载只在运行期决定一次。

API 提交前的预检与 worker 内的真实执行都走这里，保证"提交时说不可隔离"
与"执行时拿不到隔离"用的是同一套判定。``untrusted`` 由调用方显式声明
（API 恒为不可信、CLI 需 ``--trusted`` 人工担保），请求体里没有这个开关。
"""
from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path

from app.errors import ConfigurationError
from app.runtime.env import with_eda_on_path
from app.runtime.isolation import (
    DockerProbe,
    SandboxPlan,
    ensure_writable_mounts,
    install_sandbox,
    resolve_sandbox,
    sandbox_mount_plan,
)
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor

#: 测试注入点：返回已探测的 docker 结论，避免每次都真的起子进程。
DockerProbeFactory = Callable[[ProcessExecutor], DockerProbe]


def _source(env: Mapping[str, str] | None) -> dict[str, str]:
    return dict(os.environ if env is None else env)


def base_executor(*, root: Path, env: Mapping[str, str] | None = None) -> ProcessExecutor:
    """只透传白名单环境变量的执行器；EDA bin 由 ``with_eda_on_path`` 前置。"""
    source = _source(env)
    base = {key: source[key] for key in PASSTHROUGH_ENV if key in source}
    return ProcessExecutor(base_env=with_eda_on_path(base), default_cwd=root)


def preflight_plan(
    *,
    root: Path,
    env: Mapping[str, str] | None = None,
    probe_factory: DockerProbeFactory | None = None,
) -> SandboxPlan:
    """提交前的 fail-closed 判定：拿不到隔离就在这里抛 ``IsolationUnavailableError``。"""
    executor = base_executor(root=root, env=env)
    probe = None if probe_factory is None else probe_factory(executor)
    return resolve_sandbox(
        executor, env=_source(env), untrusted=True, probe=probe
    )


def prepare_executor(
    *,
    root: Path,
    example_dir: Path,
    env: Mapping[str, str] | None = None,
    trusted: bool = False,
    probe_factory: DockerProbeFactory | None = None,
) -> tuple[ProcessExecutor, SandboxPlan]:
    """按可信度装配真实执行器。

    ``trusted=False``（API/默认 CLI）走 fail-closed；``trusted=True`` 是运维对本地
    输入的显式担保，仍会如实返回 ``effective=none`` 的原因。拿不到隔离时由
    :func:`resolve_sandbox` 直接抛出，不在这里静默降级。
    """
    source = _source(env)
    executor = base_executor(root=root, env=env)
    probe = None if probe_factory is None else probe_factory(executor)
    plan = resolve_sandbox(executor, env=source, untrusted=not trusted, probe=probe)
    if plan.sandboxed:
        if os.name == "nt":
            # 容器内路径与宿主不一致（C:\ vs /c/...），不假装已完成挂载策略适配。
            raise ConfigurationError(
                "当前同路径 Linux bind 策略须从 WSL/Linux 调用；不静默降级"
            )
        plan = sandbox_mount_plan(plan, repo_root=root, example_dir=example_dir)
        ensure_writable_mounts(plan)
        executor = install_sandbox(executor, plan)
    return executor, plan


__all__ = ["DockerProbeFactory", "base_executor", "prepare_executor", "preflight_plan"]
