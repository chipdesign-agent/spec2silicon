"""Phase E1.7：补丁契约 v2（硬约束 / 软指标 / REWRITE_SUSPECTED / 结构化反馈）。

对应设计文档 ``docs/contract_v2.md``。全部断言不依赖 LLM、Docker 或仿真：

* **硬约束**（白名单、禁改测试/Reference Model、SEARCH 唯一、接口不变、非空改动）
  在 soft / strict 两模式下逐项复现，拒绝码不得变化；
* **软指标**（edit_ratio / hunks / soft_over_30pct / soft_over_6hunks）只记录不拒绝；
* **尺寸闸门**只有 ``REWRITE_SUSPECTED``：绝对行数上限与比例上限**任一**触发即拒；
* **strict** 模式逐项复现 v1 的 ``EDIT_RATIO_EXCEEDED`` / ``TOO_MANY_HUNKS`` 与单行反馈；
* **反馈与提示词**不得泄露 bug 名、truth 行号、隐藏测试文件名/内容。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.debug_policy import (
    LLMDebugPolicy,
    contract_settings_from_env,
)
from app.agent.patches import (
    CHARGING_NOTE,
    CONTRACT_VERSION_SOFT,
    CONTRACT_VERSION_STRICT,
    DEFAULT_MAX_ABS_CHANGED_LINES,
    DEFAULT_MAX_HUNKS,
    DEFAULT_REWRITE_RATIO,
    ContractSettings,
    PatchRejected,
    apply_hunks,
    apply_model_patch,
    normalize_contract_mode,
    parse_patch,
)
from app.agent.prompts import (
    DEBUG_SYSTEM_PROMPT,
    DEBUG_SYSTEM_PROMPT_SOFT,
    build_debug_prompt,
)
from app.agent.spec_source import load_spec_yaml
from app.models.diagnostics import FailedTest, FailureContext
from app.models.enums import FailureKind, Verdict
from app.models.results import SimulationCounts

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "examples" / "fifo"
SPEC = load_spec_yaml(EXAMPLE / "spec.yaml")
BUG = (EXAMPLE / "bugs" / "bug_full_off_by_one.sv").read_text(encoding="utf-8")
BUG_NAME = "bug_full_off_by_one.sv"

BUG_LINE = "    assign full  = (count == CNT_W'(DEPTH - 1));"
FIXED_LINE = "    assign full  = (count == CNT_W'(DEPTH));"

#: 8 个互不相同、都在 BUG 里唯一命中的行（用于"块数 > 6"的场景）。
#: 每处替换都不改变端口/参数，因此接口校验必须通过。
EIGHT_PAIRS: tuple[tuple[str, str], ...] = (
    (BUG_LINE, "    assign full  = (count == (DEPTH - 1));"),
    ("    assign empty = (count == '0);", "    assign empty = (count == {CNT_W{1'b0}});"),
    ("            wr_ptr <= '0;", "            wr_ptr <= 0;"),
    ("            rd_ptr <= '0;", "            rd_ptr <= 0;"),
    ("            count  <= '0;", "            count  <= 0;"),
    ("            dout   <= '0;", "            dout   <= 0;"),
    ("                mem[wr_ptr] <= din;", "                mem[wr_ptr] <= din ;"),
    ("                wr_ptr      <= wr_ptr + 1'b1;", "                wr_ptr <= wr_ptr + 1'b1;"),
)


def _block(search: str, replace: str) -> str:
    return f"<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"


def _patch(*pairs: tuple[str, str]) -> str:
    return "\n".join(_block(search, replace) for search, replace in pairs)


def _synth(lines: int, *, change: int) -> tuple[str, str, tuple[tuple[str, str], ...]]:
    """合成 ``lines`` 行的文本，改前 ``change`` 行；返回 (原文, 期望文本, 单块对)。"""
    body = [f"wire w{index} = 1'b0;" for index in range(lines)]
    new = list(body)
    for index in range(change):
        new[index] = f"wire w{index} = 1'b1;"
    search = "\n".join(body[:change])
    replace = "\n".join(new[:change])
    return "\n".join(body) + "\n", "\n".join(new) + "\n", ((search, replace),)


# --------------------------------------------------------------------- 默认口径


def test_default_mode_is_soft_and_versions_are_distinct() -> None:
    settings = contract_settings_from_env()

    assert settings.mode == "soft"
    assert settings.version == CONTRACT_VERSION_SOFT == "2.0"
    assert settings.max_abs_changed_lines == DEFAULT_MAX_ABS_CHANGED_LINES == 40
    assert settings.rewrite_ratio == DEFAULT_REWRITE_RATIO == 0.9
    assert settings.max_hunks == DEFAULT_MAX_HUNKS == 6
    assert ContractSettings(mode="strict").version == CONTRACT_VERSION_STRICT == "1.0"


def test_env_limits_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTRACT_MODE", "strict")
    monkeypatch.setenv("MAX_EDIT_RATIO", "0.25")
    monkeypatch.setenv("MAX_HUNKS", "4")
    monkeypatch.setenv("MAX_ABS_CHANGED_LINES", "50")
    monkeypatch.setenv("REWRITE_RATIO", "0.8")

    settings = contract_settings_from_env()

    assert settings.mode == "strict"
    assert settings.max_edit_ratio == 0.25
    assert settings.max_hunks == 4
    assert settings.max_abs_changed_lines == 50
    assert settings.rewrite_ratio == 0.8


def test_invalid_contract_mode_is_not_silently_downgraded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONTRACT_MODE", "loose")
    with pytest.raises(ValueError):
        contract_settings_from_env()
    with pytest.raises(ValueError):
        normalize_contract_mode("loose")


# --------------------------------------------------------------------- 硬约束（两模式不变）


@pytest.mark.parametrize("mode", ["soft", "strict"])
def test_hard_constraints_reject_in_both_modes(mode: str) -> None:
    cases = [
        # 改测试文件（FILE 声明 + 正文命中，两条路径都要挡）
        (
            "FILE_NOT_ALLOWED",
            "*** FILE: verification/fifo_test.py\n" + _block(BUG_LINE, FIXED_LINE),
        ),
        ("FILE_NOT_ALLOWED", _block(BUG_LINE, FIXED_LINE + "  // 与 fifo_model.py 对齐")),
        # 路径穿越 / 非目标文件
        ("FILE_NOT_ALLOWED", "*** FILE: ../../etc/passwd\n" + _block(BUG_LINE, FIXED_LINE)),
        ("FILE_NOT_ALLOWED", "*** FILE: other.sv\n" + _block(BUG_LINE, FIXED_LINE)),
        # SEARCH 唯一性（不唯一单独用合成文本验证，见下方用例）
        ("SEARCH_NOT_FOUND", _block("这段文字不存在", "x")),
        # 非空改动
        ("UNCHANGED", _block(BUG_LINE, BUG_LINE)),
        # 接口：位宽 / 方向
        (
            "INTERFACE_CHANGED",
            _block("    output logic                  full,",
                   "    output logic [1:0]            full,"),
        ),
        (
            "INTERFACE_CHANGED",
            _block("    input  logic                  rd_en,",
                   "    inout  logic                  rd_en,"),
        ),
    ]
    for code, response in cases:
        with pytest.raises(PatchRejected) as excinfo:
            apply_model_patch(
                source=BUG,
                response=response,
                spec=SPEC,
                rtl_name=BUG_NAME,
                contract_mode=mode,
            )
        assert excinfo.value.code == code, (mode, code, response[:80])


def test_search_ambiguity_is_mode_independent() -> None:
    """SEARCH 不唯一在两种口径下都必须拒绝（合成文本保证重复两次以上）。"""
    source = "module m;\n    a;\n    a;\nendmodule\n"
    hunks = parse_patch(_block("    a;", "    b;")).hunks
    for mode in ("soft", "strict"):
        with pytest.raises(PatchRejected) as excinfo:
            apply_hunks(source, hunks, contract_mode=mode)
        assert excinfo.value.code == "SEARCH_NOT_UNIQUE"


def test_non_ansi_direction_and_width_changes_are_rejected() -> None:
    """Verilog-95 写法（方向/位宽在模块体内）在 soft 下同样不放过。"""
    cirfix = REPO_ROOT / "examples" / "cirfix_decoder_3_to_8_buggy_var"
    source = (cirfix / "rtl" / "decoder_3to8_buggy.v").read_text(encoding="utf-8")
    spec = load_spec_yaml(cirfix / "spec.yaml")
    port_line = next(line for line in source.splitlines() if "output Y7" in line)
    for replace in (
        port_line.replace("output", "inout"),
        port_line.replace("output Y7", "output [3:0] Y7"),
    ):
        with pytest.raises(PatchRejected) as excinfo:
            apply_model_patch(
                source=source,
                response=_block(port_line, replace),
                spec=spec,
                rtl_name="decoder_3to8_buggy.v",
            )
        assert excinfo.value.code == "INTERFACE_CHANGED"


# --------------------------------------------------------------------- 尺寸闸门（soft）


def test_soft_rejects_whole_file_rewrite_with_rewrite_code() -> None:
    rewritten = BUG.replace(BUG_LINE, FIXED_LINE).replace("// BUG：提前判定为满", "// fixed")
    hunks = parse_patch(_block(BUG.rstrip("\n"), rewritten.rstrip("\n"))).hunks

    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(BUG, hunks, contract_mode="soft")

    assert excinfo.value.code == "REWRITE_SUSPECTED"
    assert excinfo.value.baseline_lines == len(BUG.splitlines())
    assert excinfo.value.changed_lines == 2 * len(BUG.splitlines())
    assert excinfo.value.allowed_changed == DEFAULT_MAX_ABS_CHANGED_LINES
    assert excinfo.value.allowed_ratio == DEFAULT_REWRITE_RATIO
    # 比例线与绝对线在本例同时触发
    assert "REWRITE_RATIO" in excinfo.value.message
    assert "MAX_ABS_CHANGED_LINES" in excinfo.value.message


def test_abs_limit_triggers_alone() -> None:
    source, _, pairs = _synth(200, change=21)  # changed=42 > 40，ratio=0.21 < 0.9
    hunks = parse_patch(_patch(*pairs)).hunks

    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(source, hunks, contract_mode="soft")

    assert excinfo.value.code == "REWRITE_SUSPECTED"
    assert "MAX_ABS_CHANGED_LINES" in excinfo.value.message
    assert "REWRITE_RATIO" not in excinfo.value.message
    assert excinfo.value.changed_lines == 42
    assert excinfo.value.edit_ratio == pytest.approx(0.21)


def test_ratio_limit_triggers_alone() -> None:
    source, _, pairs = _synth(15, change=14)  # changed=28 <= 40，ratio≈1.867 >= 0.9
    hunks = parse_patch(_patch(*pairs)).hunks

    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(source, hunks, contract_mode="soft")

    assert excinfo.value.code == "REWRITE_SUSPECTED"
    assert "REWRITE_RATIO" in excinfo.value.message
    assert "MAX_ABS_CHANGED_LINES" not in excinfo.value.message


def test_soft_records_edit_ratio_over_30pct_without_rejecting() -> None:
    source, expected, pairs = _synth(20, change=5)  # ratio=0.5：旧口径必拒，新口径放行
    application = apply_hunks(source, parse_patch(_patch(*pairs)).hunks, contract_mode="soft")

    assert application.text == expected
    assert application.edit_ratio == pytest.approx(0.5)
    assert application.soft_over_30pct is True
    assert application.soft_over_6hunks is False
    assert application.contract_mode == "soft"
    assert application.contract_version == CONTRACT_VERSION_SOFT


def test_soft_allows_eight_hunks_and_records_the_flag() -> None:
    application = apply_model_patch(
        source=BUG,
        response=_patch(*EIGHT_PAIRS),
        spec=SPEC,
        rtl_name=BUG_NAME,
    )

    assert application.hunks == 8
    assert application.soft_over_6hunks is True
    assert application.contract_mode == "soft"
    assert application.edit_ratio < 0.30  # 尺寸本身很小，被拒的唯一原因只可能是块数


# --------------------------------------------------------------------- strict 复现 v1


def test_strict_rejects_edit_ratio_with_v1_code_and_single_line_feedback() -> None:
    rewritten = BUG.replace(BUG_LINE, FIXED_LINE).replace("// BUG：提前判定为满", "// fixed")
    hunks = parse_patch(_block(BUG.rstrip("\n"), rewritten.rstrip("\n"))).hunks

    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(BUG, hunks, contract_mode="strict")

    assert excinfo.value.code == "EDIT_RATIO_EXCEEDED"
    assert "整模块重写" in excinfo.value.message
    # v1 反馈必须是单行：旧录制的下一轮 prompt 依赖它的逐字节内容
    feedback = excinfo.value.as_feedback()
    assert "\n" not in feedback
    assert feedback.startswith("EDIT_RATIO_EXCEEDED — ")


def test_strict_rejects_more_than_six_hunks() -> None:
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG,
            response=_patch(*EIGHT_PAIRS),
            spec=SPEC,
            rtl_name=BUG_NAME,
            contract_mode="strict",
        )
    assert excinfo.value.code == "TOO_MANY_HUNKS"


def test_strict_allows_large_patch_below_30pct_while_soft_rejects_it() -> None:
    """v1 只看比例：200 行文件改 41 行（20.5%）放行；soft 的绝对上限把它挡住。"""
    source, _, pairs = _synth(200, change=21)
    hunks = parse_patch(_patch(*pairs)).hunks

    strict_app = apply_hunks(source, hunks, contract_mode="strict")
    assert strict_app.contract_version == CONTRACT_VERSION_STRICT

    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(source, hunks, contract_mode="soft")
    assert excinfo.value.code == "REWRITE_SUSPECTED"


# --------------------------------------------------------------------- 反馈内容


def test_soft_feedback_is_structured_and_leak_free() -> None:
    source, _, pairs = _synth(15, change=15)
    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(source, parse_patch(_patch(*pairs)).hunks, contract_mode="soft")

    exc = excinfo.value
    feedback = exc.as_feedback()

    assert feedback.startswith("PATCH_REJECTED: REWRITE_SUSPECTED")
    assert "changed_lines=" in feedback and "baseline_lines=" in feedback
    assert "允许范围" in feedback
    assert CHARGING_NOTE in feedback
    assert "SEARCH 段落必须在文件中唯一出现" in feedback
    assert exc.charging == CHARGING_NOTE
    # 反馈里不得出现任何可能指向答案的东西
    for forbidden in (
        "fifo_test.py",
        "fifo_hidden_test.py",
        "fifo_model.py",
        "truth",
        "golden",
        "bug_",
        "verification_hidden",
    ):
        assert forbidden not in feedback


def test_rejection_to_dict_is_pure_addition() -> None:
    source, _, pairs = _synth(15, change=15)
    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(source, parse_patch(_patch(*pairs)).hunks, contract_mode="soft")

    payload = excinfo.value.to_dict()
    for key in (
        "code",
        "message",
        "detail",
        "allowed_changed",
        "allowed_ratio",
        "baseline_lines",
        "changed_lines",
        "edit_ratio",
        "charging",
        "contract_mode",
    ):
        assert key in payload
    assert payload["code"] == "REWRITE_SUSPECTED"


# --------------------------------------------------------------------- 提示词双版本


def test_strict_prompt_keeps_v1_size_rule() -> None:
    assert "- 改动行数不得超过 RTL 总行数的 30%" in DEBUG_SYSTEM_PROMPT
    assert "REWRITE_SUSPECTED" not in DEBUG_SYSTEM_PROMPT
    assert "- 改动行数不得超过 RTL 总行数的 30%" not in DEBUG_SYSTEM_PROMPT_SOFT
    assert "REWRITE_SUSPECTED" in DEBUG_SYSTEM_PROMPT_SOFT
    # 只替换那一处：strict 的行在 soft 里都能找到，删掉新增的 3 行就与 soft 一致
    strict_lines = DEBUG_SYSTEM_PROMPT.splitlines()
    soft_lines = DEBUG_SYSTEM_PROMPT_SOFT.splitlines()
    removed = [line for line in strict_lines if line not in soft_lines]
    added = [line for line in soft_lines if line not in strict_lines]
    assert removed == [
        "- 改动行数不得超过 RTL 总行数的 30%（超过即判定为整模块重写并拒绝）。"
    ]
    assert len(added) == 3, "soft 提示只能新增“双向计行”那三行"


def test_build_debug_prompt_switches_system_prompt_by_mode() -> None:
    kwargs = {"rtl": BUG, "failure_report": "tests=7 failures=2"}
    soft = build_debug_prompt(SPEC, **kwargs).text
    strict = build_debug_prompt(SPEC, contract_mode="strict", **kwargs).text

    assert "REWRITE_SUSPECTED" in soft
    assert "- 改动行数不得超过 RTL 总行数的 30%" in strict
    assert soft != strict
    # 规格与 RTL 数据区两模式一致
    for text in (soft, strict):
        assert BUG_LINE.strip() in text


# --------------------------------------------------------------------- 端到端泄漏


class _CapturingLLM:
    name = "capture"

    def __init__(self, response: str) -> None:
        self.response = response
        self.prompts: list[str] = []

    def generate(self, *, prompt: str, hint: str = "") -> str:
        self.prompts.append(prompt)
        return self.response


def _context() -> FailureContext:
    return FailureContext(
        run_id="run-e17-leak",
        design="fifo",
        rtl="bugs/bug_x.sv",
        verdict=Verdict.FAIL,
        failure_kind=FailureKind.SIMULATION_MISMATCH,
        counts=SimulationCounts(tests=7, failures=2, skipped=0),
        failed_tests=[FailedTest(name="test_full_flag", message_head="周期 4 不一致")],
        seed=20261112,
        debug_round=1,
    )


def _scenario(tmp_path: Path) -> Path:
    """带 canary 的现场：golden 与隐藏测试集都放了独特标记。"""
    (tmp_path / "rtl").mkdir(parents=True, exist_ok=True)
    (tmp_path / "rtl" / "fifo.sv").write_text(
        "// GOLDEN_RTL_CANARY_E17\n" + BUG.replace(BUG_LINE, FIXED_LINE), encoding="utf-8"
    )
    (tmp_path / "bugs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "bugs" / "bug_x.sv").write_text(BUG, encoding="utf-8")
    hidden = tmp_path / "verification_hidden"
    hidden.mkdir(parents=True, exist_ok=True)
    (hidden / "fifo_hidden_test.py").write_text(
        '"""HIDDEN_ONLY_CANARY_E17"""\n\n'
        "async def test_hidden(dut):\n"
        "    assert True  # HIDDEN_UNIQUE_ASSERT_LINE_E17\n",
        encoding="utf-8",
    )
    return tmp_path


def test_rejection_feedback_in_next_prompt_is_leak_free(tmp_path: Path) -> None:
    # 模型看到的是去提示注释后的文本（与 LLMDebugPolicy 一致）
    from app.agent.debug_policy import strip_bug_hints_with_map

    visible = strip_bug_hints_with_map(BUG)[0]
    rewritten = visible.replace(BUG_LINE, FIXED_LINE)
    whole_file = _block(visible.rstrip("\n"), rewritten.rstrip("\n"))
    example = _scenario(tmp_path)
    llm = _CapturingLLM(whole_file)
    policy = LLMDebugPolicy(example, llm)

    first = policy.propose(context=_context(), retries=0, max_retries=2, spec=SPEC)
    assert first.next_action == "retry"
    assert "REWRITE_SUSPECTED" in first.hypothesis

    llm.response = _block(BUG_LINE, FIXED_LINE)
    policy.propose(context=_context(), retries=1, max_retries=2, spec=SPEC)
    prompt = llm.prompts[-1]

    assert "上一轮补丁被拒绝的原因" in prompt
    assert "REWRITE_SUSPECTED" in prompt
    assert "双向计行" in prompt
    for canary in (
        "GOLDEN_RTL_CANARY_E17",
        "HIDDEN_ONLY_CANARY_E17",
        "HIDDEN_UNIQUE_ASSERT_LINE_E17",
        "fifo_hidden_test.py",
        "fifo_test.py",
        "fifo_model",
        "truth",
    ):
        assert canary not in prompt, canary
