"""真实 Verilator 构建：不以 mock/fake 工具代替覆盖率证据。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.models.coverage import CoverageRun
from app.models.enums import IsolationMode, Verdict
from app.runtime.env import with_eda_on_path
from app.runtime.isolation import resolve_sandbox
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import scratch_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.coverage import CoverageRunner, parse_coverage

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/fifo"


def _run(tmp_path: Path, mode: str, suite: str) -> CoverageRun:
    executor = ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=ROOT)
    plan = resolve_sandbox(executor, requested=IsolationMode(mode), require=True)
    store = ArtifactStore(tmp_path / "artifacts")
    runner = CoverageRunner(executor, store, repo_root=ROOT, example_dir=EXAMPLE, sandbox=plan)
    testbench, expected = (
        ("verification/fifo_test.py", 7)
        if suite == "visible"
        else ("verification_hidden/fifo_hidden_test.py", 3)
    )
    normal_build = EXAMPLE / "sim_build"
    before = {str(p): p.stat().st_mtime_ns for p in normal_build.rglob("*") if p.is_file()}
    run = runner.run(testbench=testbench, expected_tests=expected)
    after = {str(p): p.stat().st_mtime_ns for p in normal_build.rglob("*") if p.is_file()}
    assert before == after, "覆盖率构建不能污染普通构建"
    assert run.execution.exit_code == 0
    assert run.counts.tests == expected
    assert run.counts.failures == run.counts.skipped == 0
    assert run.simulation_verdict is Verdict.PASS
    assert run.isolation["effective"] == mode
    assert run.coverage_dat_bytes > 0
    # H1 起覆盖率产物落在本次 scratch 工作区，不再写回 examples/<design>/out/coverage。
    run_dir = Path(run.run_dir)
    assert run_dir.is_relative_to(scratch_root()), "覆盖率运行目录必须在 scratch 工作区内"
    assert not run_dir.is_relative_to(EXAMPLE), "覆盖率构建不得写回示例目录"
    metadata = json.loads((run_dir / "workspace.json").read_text(encoding="utf-8"))
    assert metadata["kind"] == "coverage"
    assert (run_dir / "finished.json").is_file(), "运行结束后工作区必须标记为已结束"
    keys = sorted((run_dir / "build").glob("*/build-key.json"))
    assert len(keys) == 1, "每次覆盖率运行只应有一个构建目录"
    build_key = json.loads(keys[0].read_text(encoding="utf-8"))
    assert build_key["isolation"] == mode
    assert build_key["coverage"] is True
    fixture = ROOT / "tests/fixtures/coverage/verilator-5.050" / suite
    baseline = parse_coverage(
        fixture / "coverage.info", fixture / "toggle.info", fixture / "summary.txt"
    )
    # 比较计数及点集合；fixture 的绝对源路径在其他检出目录下可能不同。
    assert run.report.line == baseline.line
    assert run.report.toggle == baseline.toggle
    assert [f.line_counts for f in run.report.per_file] == [
        f.line_counts for f in baseline.per_file
    ]
    assert [f.toggle_counts for f in run.report.per_file] == [
        f.toggle_counts for f in baseline.per_file
    ]
    for ref in run.artifacts:
        store.read_bytes(ref)
    print(
        "真实覆盖率",
        run.run_dir,
        mode,
        run.report.line,
        run.report.toggle,
        "exit",
        run.execution.exit_code,
        "seconds",
        run.execution.duration_s,
    )
    return run


@pytest.mark.integration
@pytest.mark.requires_verilator
def test_host_coverage_is_separate_and_archived(tmp_path: Path) -> None:
    _run(tmp_path, "none", "visible")


@pytest.mark.integration
@pytest.mark.requires_verilator
@pytest.mark.docker
@pytest.mark.parametrize("suite", ["visible", "hidden"])
def test_docker_coverage_readonly_mounts(tmp_path: Path, suite: str) -> None:
    run = _run(tmp_path, "docker", suite)
    assert run.isolation["mounts"]["read_only"] is True
    # H1：可写挂载是本次工作区，示例目录只读。
    assert run.isolation["mounts"]["root"] == str(ROOT.resolve())
    assert run.isolation["mounts"]["writable"] == [run.run_dir]
    assert "--network=none" in run.execution.argv
    assert "--signal=KILL" in run.execution.argv
