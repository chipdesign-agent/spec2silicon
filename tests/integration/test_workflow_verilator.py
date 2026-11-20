"""Phase 3 集成测试：真实 Verilator + cocotb 跑完整工作流。

红线 1：结论只来自真实 ``results.xml``；红线 4：测试文件在整个流程中不得被改动。
本文件依赖 Phase 2 已装好的 EDA 环境（``CHIPDESIGN_EDA_PREFIX``，默认 ``~/.local/eda``）。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from app.agent.debug_policy import DebugProposal, InspectOnlyPolicy
from app.agent.designers import ExistingRTLDesigner
from app.graph import WorkflowDeps, run_workflow
from app.models.enums import RunStatus, Verdict
from app.runtime.env import EDA_PREFIX_ENV, eda_bin, with_eda_on_path
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor
from app.runtime.whitelist import CommandRegistry
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.verilator import VerilatorAdapter

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"
SPEC_PATH = EXAMPLE_DIR / "spec.yaml"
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


class _FixOncePolicy:
    """第一次失败就交回 golden RTL；后续 give_up（模拟 Phase 5 的修复能力）。"""

    def __init__(self, fixed_rtl_relpath: str) -> None:
        self._relpath = fixed_rtl_relpath
        self.calls = 0

    def propose(self, *, context, retries, max_retries, spec=None) -> DebugProposal:
        self.calls += 1
        if self.calls == 1:
            return DebugProposal(
                hypothesis=f"失败用例 {[t.name for t in context.failed_tests]} 指向指针/标志逻辑",
                next_action="retry",
                rationale="交回 golden RTL 以验证回归链路（不修改测试与 Reference Model）",
                fixed_rtl_relpath=self._relpath,
            )
        return DebugProposal(hypothesis="二次失败，停止", next_action="give_up")


def _deps(tmp_path: Path, *, rtl: str, policy=None, max_retries: int = 2) -> WorkflowDeps:
    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    executor = ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(base_env), default_cwd=REPO_ROOT
    )
    store = ArtifactStore(tmp_path / "artifacts")
    return WorkflowDeps(
        store=store,
        example_dir=EXAMPLE_DIR,
        designer=ExistingRTLDesigner(EXAMPLE_DIR, rtl),
        linter=VerilatorAdapter(executor),
        runner=CocotbRunner(executor, store, example_dir=EXAMPLE_DIR, design="fifo"),
        spec_path=SPEC_PATH,
        expected_tests=EXPECTED_TESTS,
        seed=SEED,
        timeout_s=1800.0,
        max_retries=max_retries,
        debug_policy=policy or InspectOnlyPolicy(),
    )


def _testbench_checksum() -> str:
    data = (EXAMPLE_DIR / "verification" / "fifo_test.py").read_bytes()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def test_golden_workflow_passes_with_real_evidence(tmp_path: Path):
    checksum_before = _testbench_checksum()
    deps = _deps(tmp_path, rtl="rtl/fifo.sv")

    result = run_workflow(deps, "设计 FIFO", run_id="run-wf-golden")

    assert result.status is RunStatus.PASSED, result.state.get("errors")
    report = result.report
    assert report is not None and report.status is RunStatus.PASSED
    assert report.lint is not None and report.lint.clean
    assert report.simulation is not None
    assert report.simulation.verdict is Verdict.PASS
    assert report.simulation.counts.tests == EXPECTED_TESTS
    assert report.simulation.counts.failures == 0

    # 证据链：results.xml 是真实文件，checksum 可复核
    results_path = deps.store.path_of(report.simulation.results_xml)
    assert results_path.is_file()
    assert deps.store.read_bytes(report.simulation.results_xml)

    # 红线 4：整个流程没有改动测试文件
    assert _testbench_checksum() == checksum_before
    testbench_refs = [
        ref for ref in report.artifacts if ref.kind.value == "TESTBENCH"
    ]
    assert testbench_refs, "测试文件未登记为 Artifact"
    assert testbench_refs[0].checksum == checksum_before


@pytest.mark.parametrize(
    "bug_rtl",
    [
        "bugs/bug_fwft_dout.sv",
        "bugs/bug_full_off_by_one.sv",
        "bugs/bug_read_when_empty.sv",
        "bugs/bug_shared_count_update.sv",
    ],
)
def test_buggy_workflow_reports_failure(tmp_path: Path, bug_rtl: str):
    deps = _deps(tmp_path, rtl=bug_rtl)

    result = run_workflow(deps, "设计 FIFO", run_id="run-wf-bug")

    assert result.status is RunStatus.FAILED
    report = result.report
    assert report is not None
    assert report.status is RunStatus.FAILED
    assert report.simulation is not None
    assert report.simulation.verdict is Verdict.FAIL
    assert report.simulation.counts.failures > 0, f"{bug_rtl} 的缺陷未被测试发现"
    assert report.debug_rounds == 1, "Phase 3 只做现场收集：一次失败即如实收口"
    assert report.debug_retries == 0, "give_up 不消耗 retry 预算"

    # 失败用例名来自真实 results.xml
    context_ref = result.state.get("failure_context")
    assert context_ref is not None
    payload = json.loads(deps.store.read_text(context_ref))
    failed_names = [item["name"] for item in payload["failed_tests"]]
    assert failed_names, "未从 results.xml 解析到失败用例名"


def test_workflow_retry_loop_regresses_on_fixed_rtl(tmp_path: Path):
    """Debug → 修复 → 回归：用 golden RTL 替换缺陷 RTL 后必须真实 PASS。"""
    policy = _FixOncePolicy("rtl/fifo.sv")
    deps = _deps(tmp_path, rtl="bugs/bug_write_when_full.sv", policy=policy)

    result = run_workflow(deps, "设计 FIFO", run_id="run-wf-retry")

    assert result.status is RunStatus.PASSED, result.state.get("errors")
    assert policy.calls == 1
    assert result.state["retries"] == 1
    assert result.state["rtl_relpath"] == "rtl/fifo.sv"
    assert result.report is not None
    assert result.report.debug_rounds == 1
    assert result.report.debug_retries == 1
    assert result.report.simulation is not None
    assert result.report.simulation.counts.failures == 0
    # 两次仿真的 results.xml 各成独立版本，历史不被覆盖（红线 6）
    assert deps.store.latest("run-wf-retry", "fifo_bug_write_when_full_results") is not None
    assert deps.store.latest("run-wf-retry", "fifo_fifo_results") is not None