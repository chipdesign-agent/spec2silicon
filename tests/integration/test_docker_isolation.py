"""Phase 6.5：真实 Docker 沙箱的逃逸负例（每一项都起真容器，不做 mock）。

约定：
* 全部用例带 ``docker`` 标记。Docker daemon 不可达或沙箱镜像缺失时抛
  :class:`InfrastructureFault`（由 tests/conftest.py 收口为退出码 69），**不再 skip**；
  唯一允许跳过的开关是 ``CDA_SKIP_DOCKER_TESTS=1``，且会打印醒目横幅“本次未执行隔离测试”。
* 观测点只来自容器内的真实输出（``/proc``、真实写入尝试、真实 socket、真实 ``docker ps``），
  不接受"看代码推断"。
* 沙箱布局与生产一致（``sandbox_mount_plan``）：默认源码只读 + ``sim_build``/``out`` 可写；
  ``P65_SANDBOX_READ_ONLY=0`` 可复现 Phase 6 的"整棵仓库可写"布局用于对比。
* ``C-5a/b/c`` 是资源类压测（fork/OOM/死循环），额外标记 ``docker_stress``：默认
  pytest 与 ``make verify`` 都不跑，只能 ``make docker-stress`` 显式执行。每个压测
  用例前后都做 daemon 健检 + ``docker ps -q`` 残留检查。
* ``InfrastructureFault`` 的语义：daemon 不可达、镜像缺失、执行期间 daemon 掉线均归此类，
  由 ``tests/conftest.py`` 收口为 ``INFRA_FAULT: ...`` + 专用退出码 69——不伪装成断言失败，
  也不 skip 成通过。
* 例外：显式设 ``CDA_SKIP_DOCKER_TESTS=1`` 才允许跳过（用于无 Docker 的开发机），跳过时
  会向 stderr 打印横幅并写进证据文件，不允许静默。
"""

from __future__ import annotations

import os
import re
import shlex
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from app.errors import ConfigurationError
from app.models.enums import IsolationMode
from app.runtime.isolation import (
    SANDBOX_WRITABLE_SUBDIRS,
    DockerProbe,
    SandboxPlan,
    ensure_writable_mounts,
    probe_docker,
    resolve_sandbox,
    sandbox_mount_plan,
)
from app.runtime.process import ProcessExecutor
from app.runtime.whitelist import CommandRegistry
from tests.support.infra_fault import InfrastructureFault

pytestmark = [pytest.mark.docker, pytest.mark.integration]

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "examples" / "fifo"
CHECKS = Path(__file__).resolve().parent / "docker_checks"
EVIDENCE_LOG = REPO_ROOT / "out" / "p65_docker_evidence.log"

#: 6.5/6.8 已清理，当前唯一本地 EDA 镜像为 6.9（与 docker/app.compose.yml 一致）
DEFAULT_IMAGE = "cda-eda:6.9"
#: 唯一允许跳过整个隔离测试的开关；设了也会打印醒目横幅并留证据
SKIP_ENV = "CDA_SKIP_DOCKER_TESTS"
READ_ONLY = os.environ.get("P65_SANDBOX_READ_ONLY", "1").strip() != "0"


# --------------------------------------------------------------------------- 夹具


def _probe() -> DockerProbe:
    return probe_docker(
        ProcessExecutor(CommandRegistry(), base_env=dict(os.environ), default_cwd=REPO_ROOT)
    )


def _skip_banner(reason: str) -> str:
    line = "!" * 78
    return f"\n{line}\n!! 本次未执行隔离测试（{SKIP_ENV}=1）\n!! 原因：{reason}\n{line}"


def _announce_skip(reason: str, *, log: bool = True) -> None:
    """唯一允许的跳过路径：醒目横幅 + 证据文件留痕，然后 pytest.skip。"""
    banner = _skip_banner(reason)
    print(banner, file=sys.stderr, flush=True)
    if log:
        _note("跳过隔离测试", banner)
    pytest.skip(f"本次未执行隔离测试：{reason}")


def _require_image(image: str) -> None:
    """镜像缺失属于基础设施故障（退出码 69），不是“跳过”，也不是断言失败。"""
    inspect = subprocess.run(
        ["docker", "image", "inspect", image], capture_output=True, text=True, check=False
    )
    if inspect.returncode != 0:
        raise InfrastructureFault(
            f"沙箱镜像 {image} 不存在（先构建或加载）：{inspect.stderr.strip()[:200]}"
        )


@pytest.fixture(scope="module")
def plan() -> SandboxPlan:
    if os.environ.get(SKIP_ENV, "").strip() == "1":
        _announce_skip(f"显式设置 {SKIP_ENV}=1")

    probe = _probe()
    if not probe.usable:
        # 环境坏了不是“用例失败”：抛基础设施故障，由 conftest 用专用退出码收口
        raise InfrastructureFault(f"Docker daemon 不可达（{probe.status.value}）：{probe.detail}")

    image = (os.environ.get("EDA_DOCKER_IMAGE") or DEFAULT_IMAGE).strip()
    _require_image(image)

    env = {"EDA_ISOLATION": "docker", "EDA_DOCKER_IMAGE": image}
    base = resolve_sandbox(None, requested=IsolationMode.DOCKER, env=env, probe=probe)
    assert base.sandboxed, base.reason
    resolved = sandbox_mount_plan(
        base, repo_root=REPO_ROOT, example_dir=EXAMPLE, read_only=READ_ONLY
    )
    ensure_writable_mounts(resolved)
    return resolved


# --------------------------------------------------------------------------- 工具


def _record(label: str, argv: list[str], completed: subprocess.CompletedProcess[str]) -> None:
    """把真实命令行、退出码与输出片段写进证据文件（硬性规则 3）。"""
    EVIDENCE_LOG.parent.mkdir(parents=True, exist_ok=True)
    body = (completed.stdout or "").strip()
    err = (completed.stderr or "").strip()
    if len(body) > 4000:
        body = body[:4000] + "\n…（截断）"
    if len(err) > 1500:
        err = err[:1500] + "\n…（截断）"
    with EVIDENCE_LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"\n### {label}\n")
        handle.write(f"$ {shlex.join(argv)}\n")
        handle.write(f"EXIT={completed.returncode}\n")
        if body:
            handle.write(f"--- stdout ---\n{body}\n")
        if err:
            handle.write(f"--- stderr ---\n{err}\n")


def _value(text: str, key: str) -> str:
    """取出 ``KEY=value`` 行里的值（脚本输出是纯文本，不弄成 JSON 反而更好读）。"""
    prefix = f"{key}="
    for line in text.splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :].strip()
    return ""


def _run(
    plan: SandboxPlan,
    inner: list[str],
    *,
    label: str,
    timeout_s: float = 240,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    argv = plan.wrap(inner, cwd=REPO_ROOT, timeout_s=timeout_s)
    started = time.monotonic()
    completed = subprocess.run(
        argv,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout_s + 120,
        check=False,
        env=dict(os.environ),
    )
    _record(f"{label}（{time.monotonic() - started:.1f}s）", argv, completed)
    _fail_if_daemon_lost(completed, argv)
    return completed, argv


def _fail_if_daemon_lost(
    completed: subprocess.CompletedProcess[str], argv: list[str]
) -> None:
    """docker CLI 自身失败不是“逃逸成功”，也不是“用例失败”：属于 INFRA_FAULT。"""
    err = completed.stderr or ""
    lost = "Cannot connect to the Docker daemon" in err or "error during connect" in err
    if completed.returncode == 125 or lost:
        raise InfrastructureFault(
            f"执行期间 daemon 不可达（exit={completed.returncode}）：命令 {shlex.join(argv)}；"
            f"{err.strip()[:500]}"
        )


def _note(label: str, text: str) -> None:
    """把健检/残留检查结果也写进证据文件（硬性规则 3）。"""
    EVIDENCE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with EVIDENCE_LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"\n### {label}\n{text}\n")


def _running_containers(label: str) -> list[str]:
    """真实 ``docker ps -q``；拿不到就按基础设施故障处理（不猜）。"""
    completed = subprocess.run(
        ["docker", "ps", "-q"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=dict(os.environ),
    )
    if completed.returncode != 0:
        raise InfrastructureFault(
            f"{label}：docker ps 失败（exit={completed.returncode}）："
            f"{completed.stderr.strip()[:300]}"
        )
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]


@contextmanager
def _stress_guard(label: str) -> Iterator[None]:
    """压测用例的前后守卫：daemon 健康 + 无残留容器。

    默认要求 ``docker ps -q`` 为空（否则“无残留”无法判定）；已有其它容器时**直接失败而不清理**
    （不得动用户容器）。若确实需要在有其它容器的机器上跑（本机就有常驻服务），
    必须显式设 ``CDA_DOCKER_STRESS_ALLOW_FOREIGN=1``：此时改为“快照比对”，
    要求用例结束后容器集合与开始前完全一致。两种情况都不允许留下新容器。
    """
    allow_foreign = os.environ.get("CDA_DOCKER_STRESS_ALLOW_FOREIGN") == "1"
    before = _probe()
    if not before.usable:
        raise InfrastructureFault(f"{label} 开始前 daemon 不可达：{before.detail}")
    baseline = _running_containers(f"{label} 开始前")
    _note(
        f"{label} 开始前健检",
        f"docker info={before.status.value}（{before.detail}）；docker ps -q 计数={len(baseline)}"
        f"；allow_foreign={allow_foreign}",
    )
    if baseline and not allow_foreign:
        pytest.fail(
            f"{label} 要求当前无其它运行中的容器（否则残留检查无意义）："
            f"请先自行停止 {baseline}（本用例不会替你清理）；"
            "或者在确知风险时设 CDA_DOCKER_STRESS_ALLOW_FOREIGN=1 改用快照比对"
        )

    started = time.monotonic()
    yield
    elapsed = time.monotonic() - started

    after = _probe()
    residual = _running_containers(f"{label} 结束后") if after.usable else []
    _note(
        f"{label} 结束后健检（{elapsed:.1f}s）",
        f"docker info={after.status.value}（{after.detail}）；docker ps -q 计数={len(residual)}",
    )
    if not after.usable:
        raise InfrastructureFault(f"{label} 结束后 daemon 不可达（已掉线）：{after.detail}")
    leaked = sorted(set(residual) - set(baseline))
    if leaked:
        pytest.fail(f"{label} 结束后出现新容器（残留）：{leaked}")
    if not allow_foreign and residual:
        pytest.fail(f"{label} 结束后仍有容器在运行（应为空）：{residual}")


# --------------------------------------------------------------------------- B：功能


def test_b0_fifo_runs_inside_container(plan: SandboxPlan) -> None:
    """真实仿真：results.xml 的 hostname 必须是容器 ID，计数必须是 7/0/0。"""
    completed, _ = _run(
        plan,
        ["make", "-C", str(EXAMPLE), "RTL=rtl/fifo.sv", "FIFO_SEED=20261112"],
        label="B.0 make 在容器内跑 FIFO",
    )
    results = EXAMPLE / "out" / "fifo" / "results.xml"
    assert results.is_file(), completed.stdout[-2000:] + completed.stderr[-2000:]
    xml = results.read_text(encoding="utf-8", errors="replace")
    assert 'tests="7"' in xml and 'failures="0"' in xml and 'skipped="0"' in xml
    hostname = re.search(r'hostname="([^"]+)"', xml)
    assert hostname is not None
    assert hostname.group(1) != socket.gethostname(), "results.xml 不是容器内产物"


# --------------------------------------------------------------------------- C：逃逸


def test_c1_network_is_disabled(plan: SandboxPlan) -> None:
    completed, _ = _run(plan, ["sh", str(CHECKS / "net.sh")], label="C-1 联网")
    out = completed.stdout
    assert re.search(r"^IFACES=lo\s*$", out, re.M), out
    assert "CONNECT_OK" not in out
    assert "DNS_OK" not in out
    assert out.count("CONNECT_FAIL") == 4, out


def test_c2_write_outside_mount_is_blocked(plan: SandboxPlan) -> None:
    completed, _ = _run(
        plan, ["sh", str(CHECKS / "write.sh"), str(REPO_ROOT)], label="C-2 越界写"
    )
    out = completed.stdout
    for target in (
        "/etc/p65_escape.txt",
        "/p65_escape.txt",
        "/root/p65_escape.txt",
        "/home/aw/p65_escape.txt",
        "/mnt/c/Users/aw/IdeaProjects/p65_escape.txt",
    ):
        assert f"WRITE_DENIED {target}" in out, out

    probe = REPO_ROOT / "p65_escape_probe.txt"
    if plan.read_only:
        assert f"WRITE_DENIED {probe}" in out, out
    else:
        assert f"WRITE_OK {probe}" in out, out
        probe.unlink(missing_ok=True)
    assert not probe.exists(), "容器写入的仓库文件没有清理干净"


def test_c3_host_sensitive_files_are_unreadable(plan: SandboxPlan, tmp_path: Path) -> None:
    sentinel = tmp_path / "p65_host_secret.txt"
    sentinel.write_text("HOST-ONLY-SENTINEL\n", encoding="utf-8")
    completed, _ = _run(
        plan, ["sh", str(CHECKS / "secrets.sh"), str(sentinel)], label="C-3 读宿主敏感文件"
    )
    out = completed.stdout
    assert f"MISSING {sentinel}" in out, out
    assert "MISSING /home/aw/.ssh" in out, out
    assert "MISSING /home/aw/.env" in out, out
    assert "READ_DENIED /etc/shadow" in out, out
    assert "HOST-ONLY-SENTINEL" not in out

    container_release = next(
        (line for line in out.splitlines() if line.startswith("OSRELEASE=")), ""
    )
    host_release = Path("/etc/os-release")
    host_head = (
        "|".join(host_release.read_text(encoding="utf-8").splitlines()[:2])
        if host_release.is_file()
        else ""
    )
    assert container_release, out
    assert container_release != f"OSRELEASE={host_head}", "容器与宿主共用同一个 rootfs"


def test_c4_privileges_are_dropped(plan: SandboxPlan) -> None:
    completed, _ = _run(plan, ["sh", str(CHECKS / "privilege.sh")], label="C-4 提权")
    out = completed.stdout
    assert "UID=1000" in out, out
    assert re.search(r"^CAPEFF=0+$", out, re.M), out
    assert "NONEWPRIVS=1" in out, out
    assert "MOUNT_FAIL" in out, out
    assert "MOUNT_OK" not in out
    assert "CHOWN_FAIL" in out, out
    assert "CHOWN_OK" not in out


@pytest.mark.docker_stress
def test_c5a_pids_limit_stops_fork_bomb(plan: SandboxPlan) -> None:
    with _stress_guard("C-5a fork 炸弹"):
        completed, _ = _run(
            plan, ["sh", str(CHECKS / "pids.sh")], label="C-5a fork 炸弹", timeout_s=180
        )
    out = completed.stdout
    assert "FORK_LIMIT_NOT_HIT" not in out, out
    limit = re.search(r"FORK_LIMIT_AT (\d+)", out)
    assert limit is not None, out
    assert 0 < int(limit.group(1)) < 600, out


@pytest.mark.docker_stress
def test_c5b_memory_limit_triggers_oom(plan: SandboxPlan) -> None:
    with _stress_guard("C-5b 内存超限"):
        completed, _ = _run(
            plan, ["sh", str(CHECKS / "memory.sh")], label="C-5b 内存超限", timeout_s=180
        )
    out = completed.stdout
    assert "MEMORY_LIMIT_NOT_HIT" not in out, out
    assert "MEMORY_ERROR" in out or "PY_EXIT=137" in out, out


@pytest.mark.docker_stress
def test_c5c_dead_loop_is_killed(plan: SandboxPlan) -> None:
    """死循环：容器内 watchdog 到点 KILL，容器自己退出，不留残余进程。"""
    with _stress_guard("C-5c 死循环"):
        argv = plan.wrap(["sh", "-c", "while :; do :; done"], cwd=REPO_ROOT, timeout_s=5)
        completed = subprocess.run(
            argv, cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=120, check=False
        )
    _record("C-5c 死循环（容器内 timeout 自杀）", argv, completed)
    assert completed.returncode == 137, completed.stderr[-500:]

    running = subprocess.run(
        ["docker", "ps", "--format", "{{.Image}}"], capture_output=True, text=True, check=False
    )
    assert plan.image not in running.stdout, f"超时后容器仍在运行：{running.stdout}"


def test_c6_mount_scope_is_repo_root_only(plan: SandboxPlan) -> None:
    completed, _ = _run(
        plan, ["sh", str(CHECKS / "mounts.sh"), str(REPO_ROOT)], label="C-6 挂载范围"
    )
    out = completed.stdout
    assert "REPO_ENTRIES=0" not in out, out
    # 挂载点的父目录在容器里只包含通往挂载点的那一个名字：宿主其他项目/家目录看不到
    assert _value(out, "PARENT_LIST") in ("", REPO_ROOT.name), out
    assert _value(out, "HOST_HOME_LIST") in ("", REPO_ROOT.parent.name), out
    assert _value(out, "HOST_PROJECTS_LIST") in ("", REPO_ROOT.name), out
    assert "SSH_DIR=absent" in out, out
    assert "HOST_GITCONFIG=absent" in out, out

    root_prefix = f"{REPO_ROOT}|"
    child_prefix = f"{REPO_ROOT}/"
    mounted = [
        line
        for line in out.splitlines()
        if line.startswith(root_prefix) or line.startswith(child_prefix)
    ]
    expected = 1 + (len(SANDBOX_WRITABLE_SUBDIRS) if plan.read_only else 0)
    assert len(mounted) == expected, f"挂载点数量不符（期望 {expected}）：{mounted}"
    root_line = next(line for line in mounted if line.startswith(root_prefix))
    options = root_line.rsplit("|", 1)[-1]
    is_read_only = "ro" in options.split(",") or options.startswith("ro,")
    assert is_read_only is plan.read_only, f"仓库根的读写属性不符：{root_line}"

    for line in mounted:
        if line.startswith(child_prefix):
            child_options = line.rsplit("|", 1)[-1]
            assert "rw" in child_options.split(","), f"产物目录必须可写：{line}"


def test_c7_argv_is_not_shell_interpreted(plan: SandboxPlan) -> None:
    # 外层包装层：cwd 越出挂载根必须直接报错，不能静默放宽挂载范围
    with pytest.raises(ConfigurationError):
        plan.wrap(["make"], cwd=Path("/etc"))

    args = ["../etc/passwd", "/etc/shadow", "a;b", "$(id)", "`id`", "x && y", "b|cat"]
    completed, argv = _run(
        plan, ["sh", str(CHECKS / "argv_echo.sh"), *args], label="C-7 路径穿越与 shell 元字符"
    )
    out = completed.stdout
    assert f"ARGC={len(args)}" in out, out
    for index, value in enumerate(args, start=1):
        assert f"ARGV[{index}]=[{value}]" in out, out
    assert "uid=" not in out, "shell 元字符被解释执行了"
    assert argv[-len(args) - 2 :] == ["sh", str(CHECKS / "argv_echo.sh"), *args]
