"""Phase 5.5：LLMDebugPolicy 的边界（只收补丁、不碰测试、不覆盖历史版本）。

Phase 5 的这条单测断言的是"模型输出完整模块"的旧契约；Phase 5.5 的 B 项把它改成
"只接受行级补丁，由确定性代码应用"，因此这里的断言做了**重写**（不是放宽）：
新增了拒绝分支、拒绝反馈注入、补丁日志等更严的断言，见 PROGRESS.md §Phase 5.5。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agent.debug_policy import (
    LLMDebugPolicy,
    render_failure_report,
    strip_bug_hints,
    strip_bug_hints_with_map,
)
from app.agent.patches import ContractSettings
from app.agent.spec_source import load_spec_yaml
from app.errors import LLMUnavailableError
from app.models.diagnostics import FailedTest, FailureContext
from app.models.enums import FailureKind, Verdict
from app.models.results import SimulationCounts

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "examples" / "fifo"
GOLDEN = load_spec_yaml(EXAMPLE / "spec.yaml")
BUG_SAMPLE = (EXAMPLE / "bugs" / "bug_full_off_by_one.sv").read_text(encoding="utf-8")

BUG_FULL_LINE = "    assign full  = (count == CNT_W'(DEPTH - 1));"
FIXED_FULL_LINE = "    assign full  = (count == CNT_W'(DEPTH));"

VALID_PATCH = f"""<<<<<<< SEARCH
{BUG_FULL_LINE}
=======
{FIXED_FULL_LINE}
>>>>>>> REPLACE
"""


class CapturingLLM:
    name = "capture"

    def __init__(self, response: str = VALID_PATCH) -> None:
        self.response = response
        self.prompts: list[str] = []

    def generate(self, *, prompt: str, hint: str = "") -> str:
        self.prompts.append(prompt)
        return self.response


class UnavailableLLM:
    name = "unavailable"

    def generate(self, *, prompt: str, hint: str = "") -> str:
        raise LLMUnavailableError("录制中没有这次调用的响应")


def _context(rtl: str = "bugs/bug_x.sv", **overrides) -> FailureContext:
    payload = {
        "run_id": "run-debug-unit",
        "design": "fifo",
        "rtl": rtl,
        "verdict": Verdict.FAIL,
        "failure_kind": FailureKind.SIMULATION_MISMATCH,
        "counts": SimulationCounts(tests=7, failures=2, skipped=0),
        "failed_tests": [
            FailedTest(name="test_full_flag_and_overflow_write", message_head="周期 4 不一致"),
            FailedTest(name="test_wrap_around_multiple_rounds", message_head="周期 9 不一致"),
        ],
        "seed": 20261112,
        "debug_round": 1,
    }
    payload.update(overrides)
    return FailureContext(**payload)


def _example_dir(tmp_path: Path, rtl: str = "bugs/bug_x.sv", code: str = BUG_SAMPLE) -> Path:
    path = tmp_path / rtl
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code, encoding="utf-8")
    return tmp_path


def test_strip_bug_hints_removes_only_hint_comments() -> None:
    stripped = strip_bug_hints(BUG_SAMPLE)

    assert "BUG" not in stripped
    assert "故意缺陷" not in stripped
    assert "module fifo" in stripped
    assert "endmodule" in stripped


def test_strip_bug_hints_keeps_untouched_text_identical() -> None:
    code = "// FR-002：由 count 派生\nmodule fifo; endmodule\n"
    assert strip_bug_hints(code) == code


def test_strip_bug_hints_map_points_back_to_original_lines() -> None:
    visible, line_map = strip_bug_hints_with_map(BUG_SAMPLE)

    assert len(visible.splitlines()) == len(line_map)
    index = visible.splitlines().index(BUG_FULL_LINE)
    assert line_map[index] == BUG_SAMPLE.splitlines().index(BUG_FULL_LINE) + 1


def test_render_failure_report_uses_real_counts_and_names() -> None:
    report = render_failure_report(_context())

    assert "failures=2" in report
    assert "test_full_flag_and_overflow_write" in report
    assert "seed=20261112" in report
    assert "bugs/bug_x.sv" in report


def test_policy_applies_patch_and_writes_generated_file(tmp_path: Path) -> None:
    example_dir = _example_dir(tmp_path)
    llm = CapturingLLM()
    policy = LLMDebugPolicy(example_dir, llm, label="LLM_MODE=record")

    proposal = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)

    assert proposal.next_action == "retry"
    assert proposal.fixed_rtl_relpath is not None
    assert proposal.fixed_rtl_relpath.startswith("generated/fifo_bug_x_")
    assert proposal.fixed_rtl_relpath.endswith("_dbg1_r1.sv")
    fixed = (example_dir / proposal.fixed_rtl_relpath).read_text(encoding="utf-8")
    assert FIXED_FULL_LINE in fixed
    assert BUG_FULL_LINE not in fixed
    # 只改了那一行：其余内容逐字节保留
    assert fixed.splitlines()[:10] == strip_bug_hints(BUG_SAMPLE).splitlines()[:10]
    assert "LLM_MODE=record" in proposal.rationale
    assert "补丁" in proposal.hypothesis

    prompt = llm.prompts[0]
    assert "FR-001" in prompt
    assert "test_full_flag_and_overflow_write" in prompt
    assert "<<<<<<< SEARCH" in prompt  # 提示词明确要求补丁格式
    # 缺陷提示不能随 RTL 一起发给模型（否则等于把答案给了模型）
    assert "BUG" not in prompt
    assert "故意缺陷" not in prompt
    # 两段运行期文本都必须落在数据区里
    assert prompt.count("<<<BEGIN UNTRUSTED DATA>>>") == 2


def test_policy_records_accepted_patch_log(tmp_path: Path) -> None:
    example_dir = _example_dir(tmp_path)
    policy = LLMDebugPolicy(example_dir, CapturingLLM())

    proposal = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)

    assert "补丁日志" in proposal.rationale
    logs = list((example_dir / "generated" / "patches").glob("*.json"))
    assert len(logs) == 1
    payload = json.loads(logs[0].read_text(encoding="utf-8"))
    assert payload["decision"] == "accepted"
    assert payload["patch"]["hunks"] == 1
    assert payload["patch"]["touched"] == [[32, 32]]
    assert payload["patch"]["edit_ratio"] < 0.30
    assert len(payload["response_sha256"]) == 64


def test_rejected_patch_counts_as_retry_and_feeds_back_reason(tmp_path: Path) -> None:
    """NO_PATCH 之类的拒绝：本轮仍算一次 retry，原因注入下一轮提示词并留下日志。"""
    example_dir = _example_dir(tmp_path)
    llm = CapturingLLM("我修好了，但是不贴补丁。")
    policy = LLMDebugPolicy(example_dir, llm)

    first = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)

    assert first.next_action == "retry"
    assert first.fixed_rtl_relpath == "bugs/bug_x.sv"  # 未改动任何文件
    assert "NO_PATCH" in first.rationale
    assert not (example_dir / "generated" / "fifo_bug_x_0.sv").exists()

    llm.response = VALID_PATCH
    second = policy.propose(
        context=_context(debug_round=2), retries=1, max_retries=2, spec=GOLDEN
    )
    assert second.next_action == "retry"
    assert second.fixed_rtl_relpath.startswith("generated/")
    # 第二轮提示词必须带上上一轮的拒绝原因
    assert "上一轮补丁被拒绝的原因" in llm.prompts[1]
    assert "NO_PATCH" in llm.prompts[1]

    rejected_logs = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in (example_dir / "generated" / "patches").glob("*.json")
    ]
    decisions = sorted(item["decision"] for item in rejected_logs)
    assert decisions == ["accepted", "rejected"]
    rejection = next(item for item in rejected_logs if item["decision"] == "rejected")
    assert rejection["rejection"]["code"] == "NO_PATCH"


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (
            "<<<<<<< SEARCH\n    assign empty = (count == 0);\n=======\nb\n>>>>>>> REPLACE\n",
            "SEARCH_NOT_FOUND",
        ),
        (
            "*** FILE: verification/fifo_test.py\n"
            "<<<<<<< SEARCH\nx\n=======\ny\n>>>>>>> REPLACE\n",
            "FILE_NOT_ALLOWED",
        ),
        (
            "<<<<<<< SEARCH\n    parameter int DEPTH      = 16\n"
            "=======\n    parameter int DEPTH      = 8\n>>>>>>> REPLACE\n",
            "INTERFACE_CHANGED",
        ),
    ],
)
def test_each_rejection_code_is_reported(tmp_path: Path, response: str, code: str) -> None:
    policy = LLMDebugPolicy(_example_dir(tmp_path), CapturingLLM(response))

    proposal = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)

    assert proposal.next_action == "retry"
    assert code in proposal.rationale


def test_whole_module_rewrite_is_rejected(tmp_path: Path) -> None:
    """整文件替换：strict → EDIT_RATIO_EXCEEDED；soft（默认）→ REWRITE_SUSPECTED。

    注意补丁打在**模型看到的文本**（已去提示注释）上，所以 SEARCH 也用这一份。
    """
    visible = strip_bug_hints(BUG_SAMPLE)
    rewritten = visible.replace(BUG_FULL_LINE, FIXED_FULL_LINE)
    response = (
        "<<<<<<< SEARCH\n"
        + visible.rstrip("\n")
        + "\n=======\n"
        + rewritten.rstrip("\n")
        + "\n>>>>>>> REPLACE\n"
    )

    example_dir = _example_dir(tmp_path)
    strict_policy = LLMDebugPolicy(
        example_dir,
        CapturingLLM(response),
        contract=ContractSettings(mode="strict", max_edit_ratio=0.30, max_hunks=6),
    )
    strict = strict_policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)
    assert strict.next_action == "retry"
    assert "EDIT_RATIO_EXCEEDED" in strict.rationale
    assert strict.fixed_rtl_relpath == "bugs/bug_x.sv"
    assert not list((example_dir / "generated").glob("*.sv"))

    soft = LLMDebugPolicy(example_dir, CapturingLLM(response))
    proposal = soft.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)
    assert proposal.next_action == "retry"
    assert "REWRITE_SUSPECTED" in proposal.rationale
    assert "双向计行" in proposal.rationale
    assert proposal.fixed_rtl_relpath == "bugs/bug_x.sv"
    assert not list((example_dir / "generated").glob("*.sv"))


def test_policy_reuses_identical_fix_and_versions_a_different_one(tmp_path: Path) -> None:
    """相同内容复用同一文件（replay 反复跑不涨版本）；内容变了才新开版本且不覆盖旧证据。"""
    example_dir = _example_dir(tmp_path)
    llm = CapturingLLM()
    policy = LLMDebugPolicy(example_dir, llm)

    first = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)
    again = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)

    assert first.fixed_rtl_relpath == again.fixed_rtl_relpath

    first_path = example_dir / first.fixed_rtl_relpath
    original_bytes = first_path.read_bytes()

    llm.response = VALID_PATCH.replace(
        "=======\n" + FIXED_FULL_LINE,
        "=======\n" + FIXED_FULL_LINE + "\n    // 另一版补丁",
    )
    third = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)

    assert third.fixed_rtl_relpath is not None
    assert third.fixed_rtl_relpath != first.fixed_rtl_relpath
    assert Path(third.fixed_rtl_relpath).name.endswith("_v2.sv")
    # 红线 6：第一份修复逐字节未被覆盖
    assert first_path.read_bytes() == original_bytes

    # replay 用同一个 run_id 重跑时，必须命中已存在的 _v2，而不是继续 _v3/_v4 膨胀
    fourth = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)
    assert fourth.fixed_rtl_relpath == third.fixed_rtl_relpath


def test_fix_filename_distinguishes_samples(tmp_path: Path) -> None:
    """不同缺陷样本各自保留一份修复产物（否则只能靠 _v2 后缀区分，容易被误读）。"""
    example_dir = _example_dir(tmp_path, rtl="bugs/bug_x.sv")
    _example_dir(tmp_path, rtl="bugs/bug_y.sv")
    policy = LLMDebugPolicy(example_dir, CapturingLLM())

    first = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)
    second = policy.propose(
        context=_context(rtl="bugs/bug_y.sv"), retries=0, max_retries=2, spec=GOLDEN
    )

    assert first.fixed_rtl_relpath != second.fixed_rtl_relpath
    assert "bug_x" in first.fixed_rtl_relpath
    assert "bug_y" in second.fixed_rtl_relpath


def test_policy_gives_up_without_spec(tmp_path: Path) -> None:
    llm = CapturingLLM()
    policy = LLMDebugPolicy(_example_dir(tmp_path), llm)

    proposal = policy.propose(context=_context(), retries=0, max_retries=2, spec=None)

    assert proposal.next_action == "give_up"
    assert "缺少已校验规格" in proposal.rationale
    assert llm.prompts == []


def test_policy_gives_up_before_calling_model_when_budget_exhausted(tmp_path: Path) -> None:
    llm = CapturingLLM()
    policy = LLMDebugPolicy(_example_dir(tmp_path), llm)

    proposal = policy.propose(context=_context(), retries=2, max_retries=2, spec=GOLDEN)

    assert proposal.next_action == "give_up"
    assert "max_retries=2" in proposal.rationale
    assert llm.prompts == []


def test_policy_rejects_path_escape(tmp_path: Path) -> None:
    llm = CapturingLLM()
    policy = LLMDebugPolicy(_example_dir(tmp_path), llm)

    proposal = policy.propose(
        context=_context(rtl="../outside.sv"), retries=0, max_retries=2, spec=GOLDEN
    )

    assert proposal.next_action == "give_up"
    assert "越出示例目录" in proposal.rationale
    assert llm.prompts == []


def test_policy_gives_up_when_rtl_missing(tmp_path: Path) -> None:
    policy = LLMDebugPolicy(tmp_path, CapturingLLM())

    proposal = policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)

    assert proposal.next_action == "give_up"
    assert "待修复 RTL 不存在" in proposal.rationale


def test_policy_lets_llm_unavailable_propagate(tmp_path: Path) -> None:
    policy = LLMDebugPolicy(_example_dir(tmp_path), UnavailableLLM())

    with pytest.raises(LLMUnavailableError):
        policy.propose(context=_context(), retries=0, max_retries=2, spec=GOLDEN)
