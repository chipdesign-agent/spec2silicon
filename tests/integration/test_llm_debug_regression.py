"""Phase 5 集成测试：4 个固定缺陷样本 → 自动修复 → 真实回归。

模型在这里是 ``ScriptedLLM``（按 Phase 5.5 的契约返回**行级补丁**），因此本文件证明的是
**调试链路的正确性**（失败现场 → 确定性应用补丁 → 修复产物 → 重新 lint/仿真 →
results.xml 判定 → 测试 checksum 不变），而不是"某个模型的能力"。
真实模型的实测证据在 ``PROGRESS.md`` 的 Phase 5.5 段落与 ``out/BENCH_DEBUG.json``。

红线 1：PASS 仍只来自真实 ``results.xml``；红线 4：测试文件 checksum 必须逐字节不变。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.agent.debug_policy import LLMDebugPolicy
from app.agent.designers import ExistingRTLDesigner
from app.agent.llm import ScriptedLLM
from app.graph import WorkflowDeps, run_workflow
from app.models.enums import ArtifactKind, RunStatus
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

#: AGENTS.md 的 4 个固定缺陷样本
BUGS = (
    "bug_full_off_by_one.sv",
    "bug_fwft_dout.sv",
    "bug_write_when_full.sv",
    "bug_reset_keeps_dout.sv",
)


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
def debug_subdir() -> Iterator[str]:
    """模型产物写到 ``generated/_pytest_*``（已被 .gitignore 忽略），用完即删。"""
    name = f"generated/_pytest_{uuid.uuid4().hex[:8]}"
    yield name
    shutil.rmtree(EXAMPLE_DIR / name, ignore_errors=True)


def _deps(tmp_path: Path, *, rtl: str, policy, max_retries: int = 2) -> WorkflowDeps:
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
        debug_policy=policy,
    )


def _testbench_checksum() -> str:
    data = (EXAMPLE_DIR / "verification" / "fifo_test.py").read_bytes()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _patch(search: str, replace: str) -> str:
    return f"<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"


#: 每个缺陷样本的**最小补丁**（只改出错的语句，模拟"模型定位到缺陷行"）。
#: 注意：SEARCH 段必须与 ``strip_bug_hints`` 之后的文本逐字符一致——提示词里看到的
#: 就是这份文本，带「BUG/故意缺陷」的注释行在送模型前已被剥掉。
GOLDEN_PATCHES = {
    "bug_full_off_by_one.sv": _patch(
        "    assign full  = (count == CNT_W'(DEPTH - 1));",
        "    assign full  = (count == CNT_W'(DEPTH));",
    ),
    "bug_fwft_dout.sv": _patch(
        "    assign dout = mem[rd_ptr];",
        "    // dout 改为寄存器输出（FR-003：非 FWFT）",
    )
    + _patch(
        "            if (rd_accept) begin\n                rd_ptr <= rd_ptr + 1'b1;",
        "            if (rd_accept) begin\n                dout   <= mem[rd_ptr];\n"
        "                rd_ptr <= rd_ptr + 1'b1;",
    )
    + _patch(
        "            count  <= '0;\n        end else begin",
        "            count  <= '0;\n            dout   <= '0;\n        end else begin",
    ),
    "bug_write_when_full.sv": _patch(
        "    assign wr_accept = wr_en;",
        "    assign wr_accept = wr_en && !full;",
    ),
    "bug_reset_keeps_dout.sv": _patch(
        "            count  <= '0;\n        end else begin",
        "            count  <= '0;\n            dout   <= '0;\n        end else begin",
    ),
}


@pytest.mark.parametrize("bug", BUGS)
def test_llm_debug_fixes_bug_and_regresses(
    tmp_path: Path, debug_subdir: str, bug: str
) -> None:
    run_id = f"run-p5-{Path(bug).stem}"
    checksum_before = _testbench_checksum()
    llm = ScriptedLLM([GOLDEN_PATCHES[bug]], name="scripted-patch")
    policy = LLMDebugPolicy(
        EXAMPLE_DIR, llm, subdir=debug_subdir, label="LLM_MODE=scripted（测试用，非真实模型）"
    )
    deps = _deps(tmp_path, rtl=f"bugs/{bug}", policy=policy)

    result = run_workflow(deps, "设计 FIFO", run_id=run_id)

    assert result.status is RunStatus.PASSED, result.state.get("errors")
    assert result.state["retries"] == 1
    report = result.report
    assert report is not None
    assert report.debug_rounds == 1
    assert report.debug_retries == 1
    assert report.simulation is not None
    # 红线 1：结论来自真实 results.xml 计数
    assert report.simulation.counts.tests == EXPECTED_TESTS
    assert report.simulation.counts.failures == 0
    assert report.simulation.verdict.value == "PASS"

    # 修复产物落在指定目录，且与缺陷文件不同
    fixed_relpath = result.state["rtl_relpath"]
    assert fixed_relpath.startswith(debug_subdir)
    fixed_path = EXAMPLE_DIR / fixed_relpath
    assert fixed_path.is_file()
    assert fixed_path.read_bytes() != (EXAMPLE_DIR / "bugs" / bug).read_bytes()

    # 模型消费次数 = 1（第一次修复即回归通过）
    assert llm.remaining == 0

    # 红线 4：测试文件逐字节未变
    assert _testbench_checksum() == checksum_before

    # DebugAttempt 里能追溯到这份修复产物
    attempts = result.state["debug_rounds"]
    assert attempts and attempts[0].rtl_ref is not None
    assert attempts[0].rtl_ref.uri.endswith(fixed_path.name)

    # 红线 6：失败版本的 results.xml 仍在，且修复后的证据是另存一份（不覆盖旧证据）
    results_refs = [
        ref for ref in deps.store.manifest(run_id) if ref.kind is ArtifactKind.RESULTS_XML
    ]
    failed_ref = next(
        (ref for ref in results_refs if ref.name == f"fifo_{Path(bug).stem}_results"), None
    )
    assert failed_ref is not None, [ref.name for ref in results_refs]
    fixed_results_name = f"fifo_{Path(fixed_relpath).stem}_results"
    fixed_ref = next((ref for ref in results_refs if ref.name == fixed_results_name), None)
    assert fixed_ref is not None, [ref.name for ref in results_refs]
    # 两次仿真的证据是两份不同内容，说明失败现场没被覆盖
    assert fixed_ref.checksum != failed_ref.checksum


def test_llm_debug_does_not_fake_a_fix_when_output_unusable(
    tmp_path: Path, debug_subdir: str
) -> None:
    """模型只给不可解析的输出时必须是 FAILED（退出码 1），而不是"看起来修好了"。

    Phase 5.5 起补丁解析失败 → 该轮被拒（``NO_PATCH``）并计入 retry；两轮都拿不到
    可用补丁后 ``max_retries`` 用尽 → ``give_up``。断言重点不变：结论仍来自真实
    ``results.xml``、没有生成任何 ``.sv`` 修复产物、拒绝原因可审计。
    """
    policy = LLMDebugPolicy(
        EXAMPLE_DIR,
        ScriptedLLM(
            ["我无法修复这个问题。", "我无法修复这个问题。"], name="scripted-broken"
        ),
        subdir=debug_subdir,
        label="LLM_MODE=scripted（测试用，非真实模型）",
    )
    deps = _deps(tmp_path, rtl="bugs/bug_full_off_by_one.sv", policy=policy)

    result = run_workflow(deps, "设计 FIFO", run_id="run-p5-no-fix")

    assert result.status is RunStatus.FAILED
    # 被拒的轮次也真实消耗 retry：两轮 NO_PATCH 之后预算用尽
    assert result.state["retries"] == 2
    assert result.report is not None
    # 失败结论仍然来自真实 results.xml（failures > 0）
    assert result.report.simulation is not None
    assert result.report.simulation.counts.failures > 0
    history = " ".join(event.summary for event in result.state["history"])
    assert "NO_PATCH" in history or "补丁被拒" in history
    # 没有生成任何"修复"文件（只留 patches/*.json 拒绝记录）
    generated = EXAMPLE_DIR / debug_subdir
    assert not list(generated.glob("*.sv")) if generated.exists() else True

