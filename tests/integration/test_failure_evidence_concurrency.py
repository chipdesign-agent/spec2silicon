"""TD-04：证据根并发隔离的独立验证（WP-C）。

背景：``tests/integration/test_failure_evidence_split.py`` 的证据根必须落在仓库内
（``CocotbSimulation.relative_rtl`` 会拒绝越界候选 RTL），因此不能用 ``tmp_path``；
早期使用固定目录名，实测两个 pytest 进程同时跑同一文件时，后启动者会清掉先启动者的
证据根，表现为“取证中途 ``results.xml`` 消失”（``ArtifactNotFoundError``）——那是
假阴性，不是产品缺陷。修复方式是目录名带进程号。

本文件用**真实并发**验证隔离生效：

* 两个子进程同时跑同一批取证用例（同时覆盖 ``module-<pid>`` 与 ``chain-fifo-<pid>``）；
* 运行期间轮询 ``scratch/pytest-evidence``，断言两个进程各自的根都真实出现过；
* 两个进程都必须通过，且输出里不得出现 ``ArtifactNotFoundError``。

公共约定见 ``tests/conftest.py::repo_evidence_root``。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.runtime.env import EDA_PREFIX_ENV, eda_bin

REPO_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_ROOT = REPO_ROOT / "scratch" / "pytest-evidence"
EVIDENCE_FILE = "tests/integration/test_failure_evidence_split.py"
#: 同时覆盖两种证据根：模块级 store（``module-<pid>``）与真实链路（``chain-fifo-<pid>``）。
CONCURRENT_NODE_IDS = (
    f"{EVIDENCE_FILE}::test_both_recorders_write_their_own_file_in_one_run",
    f"{EVIDENCE_FILE}::test_fifo_enhanced_cycle_trace_reaches_debug_context",
)
#: 顺序复跑用最轻的一条（单次真实仿真）。
SEQUENTIAL_NODE_IDS = (f"{EVIDENCE_FILE}::test_plain_cocotb_run_is_unaffected",)
TIMEOUT_S = 1800
EDA_ENV = Path(os.environ.get(EDA_PREFIX_ENV, str(eda_bin().parent)))


def _verilator_path() -> Path | None:
    candidate = EDA_ENV / "bin" / "verilator"
    if candidate.is_file():
        return candidate
    found = shutil.which("verilator")
    return Path(found) if found else None


pytestmark = [
    pytest.mark.integration,
    pytest.mark.requires_verilator,
    pytest.mark.skipif(
        _verilator_path() is None,
        reason=f"未找到真实 Verilator（期望 {EDA_ENV / 'bin' / 'verilator'}）",
    ),
]


def _command(node_ids: tuple[str, ...]) -> list[str]:
    return [sys.executable, "-m", "pytest", *node_ids, "-q", "-p", "no:cacheprovider"]


def test_evidence_root_convention_is_pid_scoped(repo_evidence_root) -> None:
    """公共约定：仓库内证据根必须带进程号，否则并发会互相清空。"""
    root = repo_evidence_root("probe")

    assert root.parent == EVIDENCE_ROOT
    assert root.name == f"probe-{os.getpid()}"
    assert repo_evidence_root("probe") != repo_evidence_root("other")


def test_two_processes_do_not_clobber_each_others_evidence(tmp_path: Path) -> None:
    """两个进程同时跑取证用例：各自证据根独立存在，两边都通过。"""
    logs = [tmp_path / f"proc-{index}.log" for index in range(2)]
    processes: list[subprocess.Popen] = []
    for log in logs:
        with log.open("w", encoding="utf-8") as handle:
            processes.append(
                subprocess.Popen(
                    _command(CONCURRENT_NODE_IDS),
                    cwd=REPO_ROOT, stdout=handle, stderr=subprocess.STDOUT,
                )
            )
    observed: set[str] = set()
    deadline = time.monotonic() + TIMEOUT_S
    while any(process.poll() is None for process in processes):
        if time.monotonic() > deadline:
            for process in processes:
                process.kill()
            pytest.fail("并发子进程超时，未能在预算内完成")
        if EVIDENCE_ROOT.is_dir():
            observed.update(item.name for item in EVIDENCE_ROOT.iterdir() if item.is_dir())
        time.sleep(0.5)
    for process in processes:
        process.wait(timeout=60)

    for index, process in enumerate(processes):
        output = logs[index].read_text(encoding="utf-8", errors="replace")
        assert process.returncode == 0, (
            f"并发子进程 {index}（pid={process.pid}）失败：\n{output[-4000:]}"
        )
        assert "ArtifactNotFoundError" not in output, "并发运行把另一进程的证据根清掉了"
        assert "2 passed" in output, output[-2000:]

    pids = {process.pid for process in processes}
    assert len(pids) == 2
    for pid in pids:
        assert f"module-{pid}" in observed, (
            f"没有观察到 pid={pid} 的模块级证据根；实际观察到 {sorted(observed)}"
        )
        assert f"chain-fifo-{pid}" in observed, (
            f"没有观察到 pid={pid} 的链路证据根；实际观察到 {sorted(observed)}"
        )


def test_repeated_sequential_runs_are_stable(tmp_path: Path) -> None:
    """顺序复跑两次：互不影响，两次都通过。"""
    for index in range(2):
        log = tmp_path / f"seq-{index}.log"
        with log.open("w", encoding="utf-8") as handle:
            completed = subprocess.run(
                _command(SEQUENTIAL_NODE_IDS),
                cwd=REPO_ROOT, stdout=handle, stderr=subprocess.STDOUT, timeout=TIMEOUT_S,
            )
        output = log.read_text(encoding="utf-8", errors="replace")
        assert completed.returncode == 0, f"顺序复跑 {index} 失败：\n{output[-4000:]}"
        assert "ArtifactNotFoundError" not in output
        assert "1 passed" in output, output[-2000:]
