"""Phase 6 单元测试：Docker 沙箱探测、降级策略与 argv 包装。

红线 2 的机械保障：探测只能来自真实 ``docker info`` 输出；不可用时
``effective`` 必须是 ``none``（或按 ``EDA_REQUIRE_DOCKER`` 直接失败），不允许"看起来已隔离"。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.errors import ConfigurationError, IsolationUnavailableError
from app.models.enums import IsolationMode, ToolStatus
from app.runtime.isolation import (
    SANDBOX_FIXED_FLAGS,
    install_sandbox,
    probe_docker,
    requested_isolation,
    resolve_sandbox,
)
from app.runtime.process import ProcessExecutor
from app.runtime.whitelist import CommandRegistry

DOCKER = IsolationMode.DOCKER
NONE = IsolationMode.NONE
IMAGE = "alpine:3.20"


def _docker_executor(tmp_path: Path, script: str) -> ProcessExecutor:
    bin_dir = tmp_path / "bin-docker"
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe = bin_dir / "docker"
    exe.write_text("#!/bin/sh\n" + script, encoding="utf-8")
    exe.chmod(0o755)
    return ProcessExecutor(
        CommandRegistry(), base_env={"PATH": str(bin_dir)}, default_cwd=tmp_path
    )


def _ok_executor(tmp_path: Path) -> ProcessExecutor:
    return _docker_executor(tmp_path, 'echo "Server Version: 27.0.0"\n')


def _env(**overrides: str) -> dict[str, str]:
    base = {"EDA_ISOLATION": "docker", "EDA_DOCKER_IMAGE": IMAGE}
    base.update(overrides)
    return base


# --------------------------------------------------------------------------- 探测


def test_probe_reports_server_version(tmp_path: Path) -> None:
    probe = probe_docker(_ok_executor(tmp_path))
    assert probe.status is ToolStatus.OK
    assert probe.usable
    assert probe.client_version == "27.0.0"


def test_probe_daemon_unreachable_is_error(tmp_path: Path) -> None:
    executor = _docker_executor(
        tmp_path,
        'echo "Cannot connect to the Docker daemon at unix:///var/run/docker.sock" >&2\nexit 1\n',
    )
    probe = probe_docker(executor)
    assert probe.status is ToolStatus.ERROR
    assert not probe.usable
    assert "Cannot connect" in probe.detail


def test_probe_exit_zero_without_server_version_is_error(tmp_path: Path) -> None:
    probe = probe_docker(_docker_executor(tmp_path, 'echo "Client: Docker Engine"\n'))
    assert probe.status is ToolStatus.ERROR
    assert "Server Version" in probe.detail


def test_probe_missing_cli_is_not_installed(tmp_path: Path) -> None:
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    executor = ProcessExecutor(
        CommandRegistry(), base_env={"PATH": str(empty)}, default_cwd=tmp_path
    )
    probe = probe_docker(executor)
    assert probe.status is ToolStatus.NOT_INSTALLED
    assert not probe.usable


# --------------------------------------------------------------------------- 决策


def test_requested_isolation_parses_and_rejects_garbage() -> None:
    assert requested_isolation({}) is NONE
    assert requested_isolation({"EDA_ISOLATION": "DOCKER "}) is DOCKER
    with pytest.raises(ConfigurationError):
        requested_isolation({"EDA_ISOLATION": "podman"})


def test_resolve_none_stays_local() -> None:
    plan = resolve_sandbox(None, requested=NONE, env={})
    assert plan.effective is NONE
    assert not plan.sandboxed
    assert "本机" in plan.reason
    assert plan.describe()["effective"] == "none"


def test_resolve_docker_without_image_degrades(tmp_path: Path) -> None:
    plan = resolve_sandbox(
        _ok_executor(tmp_path), requested=DOCKER, env={"EDA_ISOLATION": "docker"}
    )
    assert plan.effective is NONE
    assert "EDA_DOCKER_IMAGE" in plan.reason


def test_resolve_docker_daemon_error_degrades(tmp_path: Path) -> None:
    executor = _docker_executor(tmp_path, "exit 1\n")
    plan = resolve_sandbox(executor, requested=DOCKER, env=_env())
    assert plan.effective is NONE
    assert "daemon" in plan.reason
    assert plan.probe is not None and plan.probe.status is ToolStatus.ERROR


def test_resolve_docker_require_raises_instead_of_degrading(tmp_path: Path) -> None:
    executor = _docker_executor(tmp_path, "exit 1\n")
    with pytest.raises(IsolationUnavailableError):
        resolve_sandbox(executor, requested=DOCKER, env=_env(EDA_REQUIRE_DOCKER="1"))


def test_resolve_docker_require_via_argument(tmp_path: Path) -> None:
    # 缺镜像 → 本应降级；require=True 通过参数传入（env 未设 EDA_REQUIRE_DOCKER）也必须失败
    with pytest.raises(IsolationUnavailableError):
        resolve_sandbox(
            _ok_executor(tmp_path),
            requested=DOCKER,
            env={"EDA_ISOLATION": "docker"},
            require=True,
        )


# --------------------------------------------------------------------------- fail-closed
# 不可信输入（API 提交 / LLM 生成补丁）默认必须有 Docker 隔离：拿不到就拒绝运行，
# 只有显式 EDA_ALLOW_UNSAFE_NONE=1 才放行，并在 plan 上标记 unsafe=True。


def test_untrusted_with_none_is_rejected_by_default() -> None:
    with pytest.raises(IsolationUnavailableError) as caught:
        resolve_sandbox(None, requested=NONE, env={}, untrusted=True)
    assert caught.value.context.get("reason")
    assert "EDA_ALLOW_UNSAFE_NONE" in caught.value.context.get("hint", "")


def test_untrusted_with_none_allowed_only_with_explicit_switch() -> None:
    plan = resolve_sandbox(
        None, requested=NONE, env={"EDA_ALLOW_UNSAFE_NONE": "1"}, untrusted=True
    )
    assert plan.effective is NONE
    assert plan.unsafe is True
    assert plan.describe()["unsafe"] is True
    assert "unsafe" in plan.reason


def test_untrusted_docker_unavailable_is_rejected_by_default(tmp_path: Path) -> None:
    executor = _docker_executor(tmp_path, "exit 1\n")
    with pytest.raises(IsolationUnavailableError) as caught:
        resolve_sandbox(executor, requested=DOCKER, env=_env(), untrusted=True)
    assert "daemon" in caught.value.context.get("reason", "")


def test_untrusted_docker_unavailable_degrades_unsafe_only_with_switch(tmp_path: Path) -> None:
    executor = _docker_executor(tmp_path, "exit 1\n")
    plan = resolve_sandbox(
        executor, requested=DOCKER, env=_env(EDA_ALLOW_UNSAFE_NONE="1"), untrusted=True
    )
    assert plan.effective is NONE
    assert plan.unsafe is True
    assert "unsafe" in plan.reason


def test_trusted_none_is_not_marked_unsafe() -> None:
    plan = resolve_sandbox(None, requested=NONE, env={"EDA_ALLOW_UNSAFE_NONE": "1"})
    assert plan.effective is NONE
    assert plan.unsafe is False, "开关只对不可信输入生效，不能给普通本地运行贴标签"


def test_unsafe_switch_rejects_garbage() -> None:
    with pytest.raises(ConfigurationError):
        resolve_sandbox(None, requested=NONE, env={"EDA_ALLOW_UNSAFE_NONE": "maybe"})


def test_resolve_docker_ok_when_probe_passed(tmp_path: Path) -> None:
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env())
    assert plan.effective is DOCKER
    assert plan.sandboxed
    assert plan.image == IMAGE
    assert "network=none" in plan.reason


def test_resolve_reuses_injected_probe(tmp_path: Path) -> None:
    ok = probe_docker(_ok_executor(tmp_path))
    # executor 指向不存在的 docker：若没有复用注入的 probe，就会误判为 ERROR
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    executor = ProcessExecutor(
        CommandRegistry(), base_env={"PATH": str(empty)}, default_cwd=tmp_path
    )
    plan = resolve_sandbox(executor, requested=DOCKER, env=_env(), probe=ok)
    assert plan.effective is DOCKER


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("EDA_DOCKER_IMAGE", "alpine:3.20 --privileged"),
        ("EDA_DOCKER_IMAGE", "UPPER/case:latest"),
        ("EDA_DOCKER_CPUS", "many"),
        ("EDA_DOCKER_MEMORY", "2gb"),
        ("EDA_DOCKER_PIDS_LIMIT", "4"),
    ],
)
def test_resolve_rejects_untrusted_limits(
    tmp_path: Path, key: str, value: str
) -> None:
    overrides = {key: value}
    if key != "EDA_DOCKER_IMAGE":
        overrides["EDA_DOCKER_IMAGE"] = IMAGE
    with pytest.raises(ConfigurationError):
        resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env(**overrides))


def test_resolve_require_flag_accepts_boolean_forms(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        resolve_sandbox(
            _ok_executor(tmp_path), requested=DOCKER, env=_env(EDA_REQUIRE_DOCKER="maybe")
        )


# --------------------------------------------------------------------------- argv


def test_wrap_passes_through_when_not_sandboxed(tmp_path: Path) -> None:
    plan = resolve_sandbox(None, requested=NONE, env={})
    inner = ["make", "-C", str(tmp_path), "RTL=rtl/fifo.sv"]
    assert plan.wrap(inner, cwd=tmp_path) == inner


def test_wrap_adds_isolation_and_limits(tmp_path: Path) -> None:
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env())
    inner = ["make", "-C", str(tmp_path), "RTL=rtl/fifo.sv"]
    outer = plan.wrap(inner, cwd=tmp_path)

    assert outer[0] == "docker"
    assert outer[1] == "run"
    for flag in SANDBOX_FIXED_FLAGS:
        assert flag in outer
    assert "--network=host" not in outer
    assert "--privileged" not in outer
    assert any(arg.startswith("--pids-limit=") for arg in outer)
    assert any(arg.startswith("--cpus=") for arg in outer)
    assert any(arg.startswith("--memory=") for arg in outer)
    assert f"--mount=type=bind,src={tmp_path.resolve()},dst={tmp_path.resolve()}" in outer
    assert f"--workdir={tmp_path.resolve()}" in outer
    # 内层 argv 原样跟在镜像之后，不改写、不拼接
    assert outer[-len(inner) :] == inner
    assert outer[outer.index(IMAGE) - 1].startswith("--")


def test_wrap_rejects_comma_in_mount_path(tmp_path: Path) -> None:
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env())
    weird = tmp_path / "a,b"
    weird.mkdir()
    with pytest.raises(ConfigurationError):
        plan.wrap(["make"], cwd=weird)


def test_wrap_requires_image(tmp_path: Path) -> None:
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=NONE, env={})
    from app.runtime.isolation import SandboxPlan  # 局部导入避免污染公共 API

    forced = SandboxPlan(requested=DOCKER, effective=DOCKER, image="", reason="test")
    with pytest.raises(ConfigurationError):
        forced.wrap(["make"], cwd=tmp_path)
    assert plan.effective is NONE


# --------------------------------------------------------------------------- 挂载布局


def test_with_mounts_derives_without_mutating(tmp_path: Path) -> None:
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env())
    derived = plan.with_mounts(root=tmp_path, read_only=True, writable=[tmp_path / "out"])
    assert plan.mount_root is None and not plan.read_only and plan.writable == ()
    assert derived.mount_root == tmp_path.resolve()
    assert derived.read_only is True
    assert derived.writable == (tmp_path.resolve() / "out",)
    assert derived.describe()["mounts"] == {
        "root": str(tmp_path.resolve()),
        "read_only": True,
        "writable": [str(tmp_path.resolve() / "out")],
    }


def test_wrap_mount_root_covers_cwd(tmp_path: Path) -> None:
    # 挂载根是仓库根、workdir 是某个子目录：两者都要落进 argv，且不改写内层 argv
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env()).with_mounts(
        root=tmp_path
    )
    inner_dir = tmp_path / "examples" / "fifo"
    inner_dir.mkdir(parents=True)
    inner = ["make", "-C", str(inner_dir), "RTL=rtl/fifo.sv"]
    outer = plan.wrap(inner, cwd=tmp_path)

    assert f"--mount=type=bind,src={tmp_path.resolve()},dst={tmp_path.resolve()}" in outer
    assert f"--workdir={tmp_path.resolve()}" in outer
    assert outer[-len(inner) :] == inner


def test_wrap_rejects_cwd_outside_mount_root(tmp_path: Path) -> None:
    # 挂载根之外的 cwd 会让挂载范围被迫放宽：直接拒绝，不静默扩权
    outside = tmp_path / "outside"
    outside.mkdir()
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env()).with_mounts(
        root=tmp_path / "repo"
    )
    with pytest.raises(ConfigurationError):
        plan.wrap(["make"], cwd=outside)


def test_wrap_read_only_root_and_writable_subdirs(tmp_path: Path) -> None:
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env()).with_mounts(
        root=tmp_path, read_only=True, writable=[tmp_path / "out", tmp_path / "sim_build"]
    )
    outer = plan.wrap(["make"], cwd=tmp_path)

    assert f"--mount=type=bind,src={tmp_path.resolve()},dst={tmp_path.resolve()},readonly" in outer
    for extra in ("out", "sim_build"):
        target = tmp_path.resolve() / extra
        mount = f"--mount=type=bind,src={target},dst={target}"
        assert mount in outer
        assert f"{mount},readonly" not in outer


def test_wrap_rejects_comma_in_writable_path(tmp_path: Path) -> None:
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env()).with_mounts(
        root=tmp_path, writable=[tmp_path / "a,b"]
    )
    with pytest.raises(ConfigurationError):
        plan.wrap(["make"], cwd=tmp_path)


def test_install_sandbox_is_noop_for_none(tmp_path: Path) -> None:
    executor = _ok_executor(tmp_path)
    plan = resolve_sandbox(None, requested=NONE, env={})
    assert install_sandbox(executor, plan) is executor
    assert not executor.sandboxed


def test_install_sandbox_wraps_executor(tmp_path: Path) -> None:
    executor = _ok_executor(tmp_path)
    plan = resolve_sandbox(executor, requested=DOCKER, env=_env())
    wrapped = install_sandbox(executor, plan)
    assert wrapped is not executor
    assert wrapped.sandboxed
    assert not executor.sandboxed


def test_wrap_adds_inner_timeout_watchdog(tmp_path: Path) -> None:
    # 宿主杀掉 docker CLI 不会停掉容器：超时必须在容器内也有一层，才能真的结束进程
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env())
    assert plan.wrap(["make"], cwd=tmp_path)[-1] == "make"

    outer = plan.wrap(["make", "-C", str(tmp_path)], cwd=tmp_path, timeout_s=30)
    budget = f"{30 + plan.timeout_grace_s}s"
    assert outer[-6:] == ["timeout", "--signal=KILL", budget, "make", "-C", str(tmp_path)]


def test_wrap_uses_host_uid_when_available(tmp_path: Path) -> None:
    plan = resolve_sandbox(_ok_executor(tmp_path), requested=DOCKER, env=_env())
    outer = plan.wrap(["make"], cwd=tmp_path)
    if hasattr(os, "getuid"):  # pragma: no branch - 平台分支
        assert f"--user={os.getuid()}:{os.getgid()}" in outer
