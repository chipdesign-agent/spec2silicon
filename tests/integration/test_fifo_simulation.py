"""Phase 2 集成测试：真实 Verilator + cocotb 仿真。

红线 1：本文件不采信任何"退出码 0"，只采信 ``results.xml`` 的真实计数；
红线 4：反向用例依赖 ``examples/fifo/bugs`` 中固定缺陷，测试与 Reference Model 不得改动。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import uuid
from pathlib import Path
from xml.etree import ElementTree

import pytest

from app.models.enums import ArtifactKind, IsolationMode, Verdict
from app.runtime.env import EDA_PREFIX_ENV, eda_bin, with_eda_on_path
from app.runtime.isolation import (
    ensure_writable_mounts,
    install_sandbox,
    resolve_sandbox,
    sandbox_mount_plan,
)
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor
from app.runtime.whitelist import CommandRegistry
from app.runtime.workspace import RunWorkspace, scratch_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.build import RECIPE
from app.tools.eda.cocotb_runner import CocotbRunner, SimulationRun
from app.tools.eda.results_xml import parse_results_xml

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"
EDA_ENV = Path(os.environ.get(EDA_PREFIX_ENV, str(eda_bin().parent)))

EXPECTED_TESTS = 7
SEED = 20261112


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


@pytest.fixture()
def runner(tmp_path: Path) -> CocotbRunner:
    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    executor = ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(base_env), default_cwd=REPO_ROOT
    )
    store = ArtifactStore(tmp_path / "artifacts")
    return CocotbRunner(executor, store, example_dir=EXAMPLE_DIR, design="fifo")


def test_golden_rtl_passes_with_real_results_xml(runner: CocotbRunner):
    run = runner.run(
        run_id="run-fifo-golden",
        rtl="rtl/fifo.sv",
        seed=SEED,
        expected_tests=EXPECTED_TESTS,
        timeout_s=1800,
    )

    # 证据链：results.xml 是真实生成的，且 tests/failures 与预期一致
    assert run.results_path.is_file()
    assert run.summary.results_xml.checksum.startswith("sha256:")
    assert run.summary.counts.tests == EXPECTED_TESTS
    assert run.summary.counts.failures == 0
    assert run.summary.counts.skipped == 0
    assert run.summary.verdict is Verdict.PASS
    assert run.summary.seed == SEED


@pytest.mark.parametrize(
    "bug_rtl",
    [
        "bugs/bug_full_off_by_one.sv",
        "bugs/bug_fwft_dout.sv",
        "bugs/bug_write_when_full.sv",
        "bugs/bug_reset_keeps_dout.sv",
        "bugs/bug_read_when_empty.sv",
        "bugs/bug_shared_count_update.sv",
    ],
)
def test_buggy_rtl_fails(runner: CocotbRunner, bug_rtl: str):
    run = runner.run(
        run_id="run-fifo-bug",
        rtl=bug_rtl,
        seed=SEED,
        expected_tests=EXPECTED_TESTS,
        timeout_s=1800,
    )

    assert run.summary.counts.tests == EXPECTED_TESTS
    assert run.summary.counts.failures > 0, f"{bug_rtl} 的缺陷未被测试发现"
    assert run.summary.verdict is Verdict.FAIL


def test_same_seed_reproduces_identical_trace(runner: CocotbRunner):
    first = runner.run(run_id="run-fifo-repro-1", seed=424242, expected_tests=EXPECTED_TESTS)
    assert first.trace_path is not None, "cocotb 未写出操作轨迹，无法验证复现性"
    first_trace = first.trace_path.read_bytes()

    second = runner.run(run_id="run-fifo-repro-2", seed=424242, expected_tests=EXPECTED_TESTS)
    assert second.trace_path is not None
    second_trace = second.trace_path.read_bytes()

    assert first_trace == second_trace, "同一 seed 两次运行的轨迹不一致（不可复现）"
    assert first.summary.counts == second.summary.counts


def test_waves_produce_real_vcd_evidence(runner: CocotbRunner):
    """打开波形就必须有真实 VCD：文件存在、非空、登记成 WAVEFORM Artifact。"""
    run = runner.run(
        run_id="run-fifo-waves",
        rtl="rtl/fifo.sv",
        seed=SEED,
        expected_tests=EXPECTED_TESTS,
        timeout_s=1800,
        waves=True,
    )

    assert run.summary.verdict is Verdict.PASS, "抓波形不得改变仿真结论"
    assert run.waveform_path is not None and run.waveform_path.is_file()
    assert run.waveform_path.stat().st_size > 0
    # Verilator 的 VCD 头部标识：确认拿到的不是空文件/日志
    head = run.waveform_path.read_text(encoding="utf-8", errors="replace")[:2000]
    assert "$enddefinitions" in head or "$var" in head, "VCD 缺少定义段，疑似不是真实波形"
    waveform = run.summary.waveform
    assert waveform is not None and waveform.kind.value == "WAVEFORM"
    assert waveform.checksum.startswith("sha256:")
    assert not (EXAMPLE_DIR / "dump.vcd").exists(), "波形应被收进本次工作区，不得散落在示例目录"


def _build_snapshot(directory: Path) -> dict[str, tuple[int, str]]:
    return {
        str(path.relative_to(directory)): (
            path.stat().st_mtime_ns,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in directory.rglob("*")
        if path.is_file()
    }


def _xml_hostnames(path: Path) -> set[str | None]:
    suites = ElementTree.fromstring(path.read_bytes()).iter("testsuite")
    return {suite.get("hostname") for suite in suites}


def _run_in_mode(
    store: ArtifactStore, executor: ProcessExecutor, run_id: str, mode: str
) -> SimulationRun:
    """跑一次并要求全部产物落在本次 scratch 工作区，不回写示例目录。"""
    runner = CocotbRunner(executor, store, example_dir=EXAMPLE_DIR)
    run = runner.run(run_id=run_id, seed=SEED, expected_tests=EXPECTED_TESTS, timeout_s=1800)

    workspace = run.workspace_path
    assert workspace is not None
    assert workspace.is_relative_to(scratch_root()), "运行工作区必须在 scratch 内"
    assert not workspace.is_relative_to(EXAMPLE_DIR), "运行工作区不得落在示例目录"
    assert run.results_path == workspace / "results.xml"

    build = runner.sim_build_dir()
    assert build.parent == workspace / "build"
    metadata = json.loads((build / "build-key.json").read_text(encoding="utf-8"))
    assert metadata["isolation"] == mode
    assert metadata["image"] == (executor.sandbox_image if mode == "docker" else "")
    assert f"SIM_BUILD={build}" in run.execution.argv
    assert not any(arg.startswith("CDA_BUILD_ISOLATION") for arg in run.execution.argv)

    assert run.execution.exit_code == 0 and not run.execution.timed_out
    assert run.summary.counts.tests == EXPECTED_TESTS
    assert run.summary.counts.failures == run.summary.counts.skipped == 0
    assert run.summary.verdict is Verdict.PASS
    assert run.trace_path == build / "op_trace.log"
    assert (build / "Vtop").is_file()
    assert (build / "op_trace.log").stat().st_size > 0

    hostnames = _xml_hostnames(run.results_path)
    assert None not in hostnames and hostnames
    if mode == "docker":
        assert executor.sandboxed
        assert socket.gethostname() not in hostnames
        assert "--network=none" in run.execution.argv
    else:
        assert not executor.sandboxed
        assert hostnames == {socket.gethostname()}
    return run


@pytest.mark.docker
def test_host_and_docker_runs_isolate_workspaces(tmp_path: Path) -> None:
    """宿主→容器→宿主：每次独立工作区，互不删改，也不碰示例目录的普通构建。"""
    base = ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=REPO_ROOT)
    plan = sandbox_mount_plan(
        resolve_sandbox(base, requested=IsolationMode.DOCKER, require=True),
        repo_root=REPO_ROOT,
        example_dir=EXAMPLE_DIR,
    )
    ensure_writable_mounts(plan)
    container = install_sandbox(base, plan)
    store = ArtifactStore(tmp_path / "artifacts")
    run_id = f"build-isolation-{uuid.uuid4().hex}"
    example_snapshot = _build_snapshot(EXAMPLE_DIR / "sim_build")
    prior_workspace = None
    prior_snapshot = None
    for index, (mode, executor) in enumerate(
        (("none", base), ("docker", container), ("none", base))
    ):
        run = _run_in_mode(store, executor, run_id, mode)
        xml = run.results_path.read_bytes()
        print(
            "BUILD_ISOLATION_EVIDENCE",
            json.dumps(
                {
                    "mode": mode,
                    "workspace": str(run.workspace_path),
                    "build": str(run.trace_path.parent if run.trace_path else None),
                    "argv": run.execution.argv,
                    "exit": run.execution.exit_code,
                    "seconds": run.execution.duration_s,
                    "counts": run.summary.counts.model_dump(),
                    "hostnames": sorted(str(name) for name in _xml_hostnames(run.results_path)),
                }
            ),
        )
        store.put_bytes(
            run_id=run_id,
            name=f"run_{index}_xml",
            data=xml,
            kind=ArtifactKind.RESULTS_XML,
            filename="results.xml",
            media_type="application/xml",
        )
        if prior_workspace is not None:
            unchanged = _build_snapshot(prior_workspace) == prior_snapshot
            assert unchanged, "后续运行不得删改前一次工作区"
        prior_workspace, prior_snapshot = run.workspace_path, _build_snapshot(run.workspace_path)
    assert _build_snapshot(EXAMPLE_DIR / "sim_build") == example_snapshot, (
        "正式入口不得写入或清理示例目录的普通构建"
    )


def test_recipe_runs_directly_in_workspace() -> None:
    """固定配方可不经 runner 直接在工作区执行，且同一构建目录再次调用复用编译产物。"""
    base = ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=REPO_ROOT)
    workspace = RunWorkspace.create("simulation", parent_run_id="recipe-direct")
    with workspace.active():
        executor = base.for_workspace(workspace.path)
        build = workspace.path / "build" / "direct"
        build.mkdir(parents=True)
        positionals = (
            str(RECIPE),
            f"RTL={EXAMPLE_DIR / 'rtl/fifo.sv'}",
            "COCOTB_TOPLEVEL=fifo",
            f"REPO_ROOT={REPO_ROOT}",
            f"SIM_BUILD={build}",
            "TRACE_FORMAT=none",
            "CDA_COVERAGE=0",
            "CDA_TEST_VISIBILITY=visible",
            f"FIFO_SEED={SEED}",
            "TEST_MODULE=fifo_test",
            f"VERIF_DIR={EXAMPLE_DIR / 'verification'}",
        )
        first = executor.run("make.run", flags=("-f",), positionals=positionals, timeout_s=1800)
        assert first.exit_code == 0 and not first.timed_out
        counts = parse_results_xml(workspace.path / "results.xml")
        assert counts.tests == EXPECTED_TESTS
        assert counts.failures == counts.skipped == 0
        assert (build / "Vtop").is_file()
        assert (build / "op_trace.log").stat().st_size > 0
        compiled = (build / "Vtop").stat().st_mtime_ns

        second = executor.run("make.run", flags=("-f",), positionals=positionals, timeout_s=1800)
        assert second.exit_code == 0 and not second.timed_out
        assert (build / "Vtop").stat().st_mtime_ns == compiled, "同一构建目录必须复用已编译产物"
