"""Phase 8b：突变注入器 / 战役判定 / truth.json 的单元测试（不启动仿真器）。

覆盖四类要求：
1. mutate 确定性（同 seed 同输出，换 seed 只变顺序不变集合）；
2. 算子正确性（7 类算子各自产生的片段改写）；
3. 丢弃逻辑（编译失败 / 等价突变 / 其他 / 超时 → verdict 映射）；
4. truth.json 格式（字段、分层、与样本数一致）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bench.mutants import campaign
from bench.mutants.mutate import (
    DESIGNS,
    OPERATORS,
    Candidate,
    MutateError,
    apply,
    generate,
    load_source,
)

MIN_CORPUS = 100

FIXTURE = """\
// 夹具：一个文件覆盖 7 类算子（== / && / + / 一元归约 / 复位值 / 位宽 / 阻塞赋值 / 敏感列表）
module fixture (
    input  logic       clk,
    input  logic       rst,
    input  logic       en,
    input  logic [7:0] din,
    output logic [7:0] q,
    output logic       flag
);
  logic [7:0] q_next;

  always_comb begin
    if (en && (din == 8'hFF)) begin
      q_next = din + 8'd1;
    end else begin
      q_next = din;
    end
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      q <= 8'h00;
    end else begin
      q <= q_next;
    end
  end

  assign flag = |q;
  // 注释里的 == 与 + 不应被突变
endmodule
"""


def _fragments(candidates: list[Candidate]) -> set[tuple[str, str]]:
    return {
        (edit.fragment_old, edit.fragment_new)
        for candidate in candidates
        for edit in candidate.edits
    }


@pytest.fixture()
def fixture_candidates() -> list[Candidate]:
    return generate(FIXTURE, design="counter", seed=7)


# ---------------------------------------------------------------------------
# 1. 确定性
# ---------------------------------------------------------------------------


def test_same_seed_is_byte_identical() -> None:
    first = generate(FIXTURE, design="counter", seed=11)
    second = generate(FIXTURE, design="counter", seed=11)
    assert [item.mutant_id for item in first] == [item.mutant_id for item in second]
    assert [json.dumps(item.as_dict(), sort_keys=True) for item in first] == [
        json.dumps(item.as_dict(), sort_keys=True) for item in second
    ]


def test_different_seed_keeps_set_but_changes_order() -> None:
    low = generate(FIXTURE, design="counter", seed=1)
    high = generate(FIXTURE, design="counter", seed=2)
    identity = lambda items: sorted(  # noqa: E731 - 测试内联小函数
        (item.operator, item.line, tuple((e.fragment_old, e.fragment_new) for e in item.edits))
        for item in items
    )
    assert identity(low) == identity(high)
    assert [item.mutant_id for item in low] != [item.mutant_id for item in high]


def test_limit_is_prefix_of_full_list() -> None:
    full = generate(FIXTURE, design="counter", seed=3)
    part = generate(FIXTURE, design="counter", seed=3, limit=3)
    assert [item.mutant_id for item in part] == [item.mutant_id for item in full][:3]


# ---------------------------------------------------------------------------
# 2. 算子正确性
# ---------------------------------------------------------------------------


def test_op_replace_covers_binary_and_unary(fixture_candidates: list[Candidate]) -> None:
    fragments = _fragments([c for c in fixture_candidates if c.operator == "op_replace"])
    assert ("&&", "||") in fragments
    assert ("==", "!=") in fragments
    assert ("+", "-") in fragments
    assert ("= |", "= &") in fragments


def test_boundary_pm1_wraps_on_width(fixture_candidates: list[Candidate]) -> None:
    fragments = _fragments([c for c in fixture_candidates if c.operator == "boundary_pm1"])
    assert ("8'hFF", "8'h00") in fragments  # +1 回绕
    assert ("8'hFF", "8'hfe") in fragments  # -1
    assert ("8'd1", "8'd0") in fragments


def test_reset_value_only_touches_reset_block(fixture_candidates: list[Candidate]) -> None:
    reset = [c for c in fixture_candidates if c.operator == "reset_value"]
    assert reset, "复位块内必须产生 reset_value 突变"
    reset_line = FIXTURE.splitlines().index("      q <= 8'h00;") + 1
    assert {c.line for c in reset} == {reset_line}
    assert ("8'h00", "8'h01") in _fragments(reset)


def test_cond_negate_wraps_expression(fixture_candidates: list[Candidate]) -> None:
    fragments = _fragments([c for c in fixture_candidates if c.operator == "cond_negate"])
    assert ("en && (din == 8'hFF)", "!(en && (din == 8'hFF))") in fragments
    assert ("rst", "!(rst)") in fragments


def test_width_truncate_zeroes_top_bit(fixture_candidates: list[Candidate]) -> None:
    truncate = [c for c in fixture_candidates if c.operator == "width_truncate"]
    fragments = _fragments(truncate)
    # 保持声明位宽、只丢掉右值最高位（声明收窄会被 Verilator WIDTH* 警告判成编译错误）
    assert ("= din;", "= {1'b0, din[6:0]};") in fragments
    assert ("<= q_next;", "<= {1'b0, q_next[6:0]};") in fragments
    mutated = apply(FIXTURE, truncate[0])
    assert "{1'b0," in mutated
    assert "[7:0]" in mutated  # 声明本身不动，避免声明/使用位宽不一致


def test_blocking_nonblocking_has_two_edits(fixture_candidates: list[Candidate]) -> None:
    blocking = [c for c in fixture_candidates if c.operator == "blocking_nonblocking"]
    assert blocking, "always_ff 内必须产生阻塞赋值突变"
    mutated_assignments = set()
    for candidate in blocking:
        assert len(candidate.edits) == 2
        header, assignment = candidate.edits
        assert header.fragment_old == "always_ff"
        assert assignment.fragment_new == "="
        mutated = apply(FIXTURE, candidate)
        assert "always @(posedge clk) begin" in mutated
        assert assignment.new_line in mutated.splitlines()
        mutated_assignments.add(assignment.new_line.strip())
    assert mutated_assignments == {"q = 8'h00;", "q = q_next;"}


def test_sensitivity_omit_uses_single_read_signal(fixture_candidates: list[Candidate]) -> None:
    omissions = [c for c in fixture_candidates if c.operator == "sensitivity_omit"]
    news = {edit.fragment_new for c in omissions for edit in c.edits}
    assert news == {"always @(en)", "always @(din)"}


def test_comments_are_never_mutated(fixture_candidates: list[Candidate]) -> None:
    comment_line = next(
        index
        for index, line in enumerate(FIXTURE.splitlines(), start=1)
        if line.lstrip().startswith("//")
    )
    assert all(candidate.line != comment_line for candidate in fixture_candidates)


def test_all_operators_present_in_fixture(fixture_candidates: list[Candidate]) -> None:
    assert {candidate.operator for candidate in fixture_candidates} == set(OPERATORS)


# ---------------------------------------------------------------------------
# 3. apply 契约
# ---------------------------------------------------------------------------


def test_apply_only_changes_target_lines(fixture_candidates: list[Candidate]) -> None:
    source_lines = FIXTURE.splitlines()
    for candidate in fixture_candidates:
        mutated = apply(FIXTURE, candidate)
        mutated_lines = mutated.splitlines()
        assert len(mutated_lines) == len(source_lines)
        changed = {
            index + 1
            for index, (old, new) in enumerate(zip(source_lines, mutated_lines, strict=True))
            if old != new
        }
        assert changed == {edit.line for edit in candidate.edits}
        assert mutated.endswith("\n") == FIXTURE.endswith("\n")


def test_apply_rejects_drifted_source(fixture_candidates: list[Candidate]) -> None:
    candidate = fixture_candidates[0]
    lines = FIXTURE.splitlines()
    index = candidate.edits[0].line - 1
    lines[index] = lines[index] + " \\ 源文件被人改过"
    with pytest.raises(MutateError):
        apply("\n".join(lines) + "\n", candidate)


@pytest.mark.parametrize("design", sorted(DESIGNS))
def test_real_designs_apply_cleanly(design: str) -> None:
    source = load_source(design)
    candidates = generate(source, design=design, seed=20261112)
    assert candidates, f"{design} 必须产生至少一个突变体"
    for candidate in candidates:
        mutated = apply(source, candidate)
        assert len(mutated.splitlines()) == len(source.splitlines())
        for edit in candidate.edits:
            assert edit.fragment_new in edit.new_line


# ---------------------------------------------------------------------------
# 4. 丢弃逻辑与检出率口径
# ---------------------------------------------------------------------------


def _fake_runner(results: list[campaign.RunResult]):
    queue = list(results)

    def runner(**_kwargs) -> campaign.RunResult:
        return queue.pop(0)

    return runner


def _sample_candidate() -> Candidate:
    return generate(FIXTURE, design="counter", seed=5)[0]


def test_classify_killed_by_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        campaign,
        "_run_once",
        _fake_runner([campaign.RunResult("killed", "tests=7 failures=1", 1.0, "x")]),
    )
    outcome = campaign._classify(_sample_candidate(), Path("m.sv"), timeout=5)
    assert outcome.verdict == "killed_visible"
    assert outcome.hidden is None


def test_classify_killed_only_by_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        campaign,
        "_run_once",
        _fake_runner(
            [
                campaign.RunResult("passed", "tests=7 failures=0", 1.0, "x"),
                campaign.RunResult("killed", "tests=5 failures=2", 1.0, "y"),
            ]
        ),
    )
    outcome = campaign._classify(_sample_candidate(), Path("m.sv"), timeout=5)
    assert outcome.verdict == "killed_hidden"


def test_classify_equivalent_when_both_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        campaign,
        "_run_once",
        _fake_runner(
            [
                campaign.RunResult("passed", "tests=7 failures=0", 1.0, "x"),
                campaign.RunResult("passed", "tests=5 failures=0", 1.0, "y"),
            ]
        ),
    )
    outcome = campaign._classify(_sample_candidate(), Path("m.sv"), timeout=5)
    assert outcome.verdict == "equivalent"


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (campaign.RunResult("no_results", "编译/展开失败（exit=2）", 1.0, "x"), "compile_failed"),
        (campaign.RunResult("no_results", "无 results.xml（exit=0）", 1.0, "x"), "other"),
        (campaign.RunResult("count_mismatch", "tests=3 期望 7", 1.0, "x"), "other"),
        (campaign.RunResult("timeout", "超时 5s", 1.0, "x"), "other"),
    ],
)
def test_classify_discards(
    monkeypatch: pytest.MonkeyPatch, result: campaign.RunResult, expected: str
) -> None:
    monkeypatch.setattr(campaign, "_run_once", _fake_runner([result]))
    outcome = campaign._classify(_sample_candidate(), Path("m.sv"), timeout=5)
    assert outcome.verdict == expected


def test_stats_rates_exclude_discards_from_denominator() -> None:
    def outcome(
        verdict: str, design: str = "counter", operator: str = "op_replace"
    ) -> campaign.Outcome:
        return campaign.Outcome(
            mutant_id=f"{design}__{operator}__L001_01",
            design=design,
            operator=operator,
            bug_line=1,
            verdict=verdict,
            detail="",
            seconds=1.0,
            visible={},
            hidden=None,
        )

    outcomes = [
        outcome("killed_visible"),
        outcome("killed_hidden"),
        outcome("equivalent"),
        outcome("equivalent"),
        outcome("compile_failed"),
        outcome("other", operator="cond_negate"),
    ]
    stats = campaign._stats(outcomes)
    overall = stats["overall"]
    assert overall["generated"] == 6
    assert overall["runnable"] == 4
    assert overall["killed"] == 2
    assert overall["detection_rate_over_runnable"] == 0.5
    assert overall["visible_only_detection_rate"] == 0.25
    assert overall["hidden_only_detection_rate"] == 0.25
    assert stats["by_design"]["counter"]["generated"] == 6
    assert stats["by_operator"]["cond_negate"]["generated"] == 1


# ---------------------------------------------------------------------------
# 5. truth.json 格式
# ---------------------------------------------------------------------------


def test_truth_json_schema() -> None:
    assert campaign.TRUTH_PATH.is_file(), "truth.json 必须随仓库提交"
    payload = json.loads(campaign.TRUTH_PATH.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert isinstance(payload["seed"], int)
    assert payload["sample_count"] == len(payload["samples"])
    assert payload["sample_count"] >= MIN_CORPUS, "有效缺陷样本必须不少于 100 个"

    design_kinds = {sample["design_kind"] for sample in payload["samples"]}
    assert design_kinds == set(DESIGNS)
    for sample in payload["samples"]:
        assert set(sample) >= {
            "sample_id",
            "design",
            "design_kind",
            "operator",
            "bug_line",
            "detected_by",
            "mutant_file",
            "mutated_line",
        }
        assert sample["operator"] in OPERATORS
        assert sample["design"] in DESIGNS
        assert isinstance(sample["bug_line"], int) and sample["bug_line"] >= 1
        assert sample["detected_by"] in {"visible", "hidden"}
        assert sample["mutant_file"].startswith("bench/mutants/work/")

    ids = [sample["sample_id"] for sample in payload["samples"]]
    assert len(ids) == len(set(ids)), "sample_id 必须唯一"
