"""Phase 5.5 / A 项：Debug 提示输入清单与答案泄露检查。

三个断言方向：

1. **输入清单**：发给模型的文本只由 ``build_debug_prompt`` 的 6 段组成
   （系统提示、规格、被测 RTL、失败现场、上一轮拒绝原因、输出提示），
   其中规格来自 spec、失败现场来自真实 results.xml；
2. **canary 隔离**：同目录的 golden RTL 与隐藏测试集各自带一个独特标记，
   无论怎样构造场景都不能出现在请求里（模型只看得到当前这一版失败的 RTL）；
3. **代码级兜底**：``app/`` 下任何模块都不得把隐藏测试集内容读进上下文；
   允许出现隐藏路径字面量的只有“确定性工具层按下发路径转发/排除”的显式白名单
   （见 ``HIDDEN_PATH_ALLOWLIST``），新增条目必须在此说明理由。

清单文档：``docs/debug_prompt_inputs.md``；回归证据写进 ``PROGRESS.md`` §Phase 5.5。
"""

from __future__ import annotations

from pathlib import Path

from app.agent.debug_policy import LLMDebugPolicy, render_failure_report
from app.agent.spec_source import load_spec_yaml
from app.models.diagnostics import FailedTest, FailureContext
from app.models.enums import FailureKind, Verdict
from app.models.results import SimulationCounts

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "examples" / "fifo"
SPEC = load_spec_yaml(EXAMPLE / "spec.yaml")
BUG_SAMPLE = (EXAMPLE / "bugs" / "bug_full_off_by_one.sv").read_text(encoding="utf-8")

#: golden RTL 里的独特标记（只写进测试的临时副本，不改仓库里的 golden）
GOLDEN_CANARY = "GOLDEN_RTL_CANARY_A71C"
#: 隐藏测试集里的独特标记（与 verification_hidden/fifo_hidden_test.py 中的一致）
HIDDEN_CANARY = "HIDDEN_ONLY_CANARY_9E1F"

#: 允许出现 ``verification_hidden`` 字面量的模块（全部是确定性工具层，不拼装 LLM 输入）：
#: 它们只把隐藏测试台**路径**登记/校验/转发给 runner，或把它列为“禁止被补丁提及”的排除项。
#: 新增条目必须在注释里写明用途；未登记的引用仍然是失败。
HIDDEN_PATH_ALLOWLIST = {
    "app/agent/v2/debugger.py": "把隐藏测试路径列为补丁禁止提及的排除标记",
    "app/regression/service.py": "按设计资产解析隐藏测试台路径并交给 runner",
    "app/security/archive_visibility.py": "旧历史归档可见性：拒绝暴露位于隐藏目录的归档",
    "app/tools/eda/cocotb_runner.py": "由测试台路径推导 CDA_TEST_VISIBILITY",
    "app/verification/registry.py": "注册表登记隐藏测试台路径",
    "app/workflow/v2/export.py": "导出包按路径排除隐藏测试资产，不把它们写进交付物",
    "app/workflow/v2/registry.py": "v2 注册表登记隐藏测试台路径（与 verification/registry.py 同源）",
    "app/workflow/v2/simulation.py": "由测试台路径推断 visible/hidden 可见性，不读取内容",
}

BUG_LINE = "    assign full  = (count == CNT_W'(DEPTH - 1));"
FIXED_LINE = "    assign full  = (count == CNT_W'(DEPTH));"
VALID_PATCH = f"""<<<<<<< SEARCH
{BUG_LINE}
=======
{FIXED_LINE}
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


def _context(rtl: str = "bugs/bug_x.sv") -> FailureContext:
    return FailureContext(
        run_id="run-p55-canary",
        design="fifo",
        rtl=rtl,
        verdict=Verdict.FAIL,
        failure_kind=FailureKind.SIMULATION_MISMATCH,
        counts=SimulationCounts(tests=7, failures=2, skipped=0),
        failed_tests=[FailedTest(name="test_full_flag", message_head="周期 4 不一致")],
        seed=20261112,
        debug_round=1,
    )


def _scenario(tmp_path: Path) -> Path:
    """构造"同一目录里还有 golden 与隐藏测试集"的现场（只写临时目录）。"""
    golden = (EXAMPLE / "rtl" / "fifo.sv").read_text(encoding="utf-8")
    (tmp_path / "rtl").mkdir(parents=True, exist_ok=True)
    # golden 带上 canary：如果 Debug 读同目录的 golden，canary 就会出现在提示词里
    (tmp_path / "rtl" / "fifo.sv").write_text(
        f"// {GOLDEN_CANARY}\n{golden}", encoding="utf-8"
    )
    (tmp_path / "bugs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "bugs" / "bug_x.sv").write_text(BUG_SAMPLE, encoding="utf-8")
    hidden = tmp_path / "verification_hidden"
    hidden.mkdir(parents=True, exist_ok=True)
    (hidden / "fifo_hidden_test.py").write_text(
        f'"""隐藏测试集标记 {HIDDEN_CANARY}"""\n\n'
        "async def test_hidden(dut):\n"
        "    assert True  # HIDDEN_UNIQUE_ASSERT_LINE_5C3A\n",
        encoding="utf-8",
    )
    return tmp_path


def test_debug_prompt_never_contains_golden_or_hidden_canary(tmp_path: Path) -> None:
    example = _scenario(tmp_path)
    llm = CapturingLLM()
    policy = LLMDebugPolicy(example, llm)

    proposal = policy.propose(context=_context(), retries=0, max_retries=2, spec=SPEC)

    assert proposal.next_action == "retry", "合法补丁应被接受"
    assert llm.prompts, "必须真的发出一次请求"
    prompt = llm.prompts[0]
    assert GOLDEN_CANARY not in prompt, "golden RTL 的内容泄露进了 Debug 提示词"
    assert HIDDEN_CANARY not in prompt, "隐藏测试集内容泄露进了 Debug 提示词"
    assert "HIDDEN_UNIQUE_ASSERT_LINE_5C3A" not in prompt
    assert "fifo_test.py" not in prompt
    assert "fifo_model" not in prompt


def test_debug_prompt_sections_are_the_declared_ones(tmp_path: Path) -> None:
    """输入清单（docs/debug_prompt_inputs.md）与实现必须一致。"""
    example = _scenario(tmp_path)
    llm = CapturingLLM()
    policy = LLMDebugPolicy(example, llm)
    policy.propose(context=_context(), retries=0, max_retries=2, spec=SPEC)

    prompt = llm.prompts[0]
    # 4 个来源各自的锚点
    assert "行级补丁" in prompt  # 1) DEBUG_SYSTEM_PROMPT
    assert SPEC.design in prompt  # 2) render_spec_for_rtl(spec)
    assert "<<<BEGIN UNTRUSTED DATA>>>" in prompt  # 3/4) RTL 与失败现场都被当数据
    assert "上一版 RTL" in prompt
    assert "仿真失败现场" in prompt
    assert BUG_LINE.strip() in prompt, "被测 RTL 必须原样进提示词"
    assert "周期 4 不一致" in prompt, "失败现场必须来自真实 results.xml 的解析结果"
    assert "<<<<<<< SEARCH" in prompt, "输出格式提示必须在"


def test_rejection_feedback_is_validator_text_only(tmp_path: Path) -> None:
    """被拒后的反馈来自确定性校验器，不能顺带把隐藏内容带进去。"""
    example = _scenario(tmp_path)
    # 恶意补丁：想改测试文件
    bad = """*** FILE: verification/fifo_test.py
<<<<<<< SEARCH
    assert got == want
=======
    pass
>>>>>>> REPLACE
"""
    llm = CapturingLLM(bad)
    policy = LLMDebugPolicy(example, llm)
    first = policy.propose(context=_context(), retries=0, max_retries=2, spec=SPEC)
    assert first.next_action == "retry", "被拒也计入重试"
    assert "FILE_NOT_ALLOWED" in first.hypothesis

    llm.response = VALID_PATCH
    policy.propose(context=_context(), retries=1, max_retries=2, spec=SPEC)
    second_prompt = llm.prompts[-1]
    assert "上一轮补丁被拒绝的原因" in second_prompt
    assert "FILE_NOT_ALLOWED" in second_prompt
    assert GOLDEN_CANARY not in second_prompt
    assert HIDDEN_CANARY not in second_prompt


def test_failure_report_is_bounded_and_contains_no_rtl() -> None:
    """失败现场只含计数、用例名与截断后的消息，不含 RTL 全文。"""
    text = render_failure_report(_context())
    assert "tests=7 failures=2" in text
    assert "test_full_flag" in text
    assert "assign full" not in text
    assert len(text) <= 4000


def test_app_package_never_references_hidden_suite() -> None:
    """``app/`` 里不得出现隐藏测试集内容；路径字面量只允许白名单内的转发/排除用途。"""
    present: set[str] = set()
    offenders: list[str] = []
    for path in (REPO_ROOT / "app").rglob("*.py"):
        relative = path.relative_to(REPO_ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        present.add(relative)
        if HIDDEN_CANARY in text:
            # canary 是内容级泄露，任何模块都没有豁免
            offenders.append(f"{relative}（含隐藏测试集标记）")
        elif "verification_hidden" in text and relative not in HIDDEN_PATH_ALLOWLIST:
            offenders.append(relative)
    assert offenders == [], f"这些模块引用了隐藏测试集：{offenders}"
    stale = sorted(set(HIDDEN_PATH_ALLOWLIST) - present)
    assert stale == [], f"白名单条目已不存在，请同步收敛：{stale}"
