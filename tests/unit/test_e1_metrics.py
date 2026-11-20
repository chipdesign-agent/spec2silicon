"""E1 指标口径单测（Wilson 边界、pass@k、拒单分类、过拟合、成本）。"""

from __future__ import annotations

import pytest

from bench.e1.metrics import (
    FORMAT_ERROR_CODES,
    THRESHOLD_CODE,
    is_format_error,
    is_threshold_rejected,
    pass_at_k,
    ratio,
    summarize,
    summarize_with_gate_blocked,
    wilson_interval,
)


def _entry(
    sample_id: str = "mutants::counter__x_01",
    *,
    status: str = "PASSED",
    visible: bool = True,
    hidden: bool | None = True,
    codes: tuple[str, ...] = (),
    locate: bool | None = None,
    rounds: int = 1,
    llm_calls: int = 1,
    edit_ratio: float | None = 0.1,
    accepted: int = 1,
    threshold_patches: tuple[dict[str, object], ...] = (),
    tokens_in: int = 100,
    tokens_out: int = 50,
    stratum: str = "counter",
    operator: str = "boundary_pm1",
    design: str = "counter",
    tier: str = "fixable",
    gate_blocked: str | None = None,
) -> dict[str, object]:
    return {
        "sample_id": sample_id,
        "design": design,
        "stratum": stratum,
        "operator": operator,
        "tier": tier,
        "status": status,
        "visible_pass": visible,
        "hidden_pass": hidden,
        "rejection_codes": list(codes),
        "locate_hit": locate,
        "rounds": rounds,
        "llm_calls": llm_calls,
        "patches": {"edit_ratio": edit_ratio, "accepted": accepted},
        "threshold_patches": list(threshold_patches),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "reasoning_tokens": 0,
        "gate_blocked": gate_blocked,
    }


# --------------------------------------------------------------------- Wilson


def test_wilson_zero_total_returns_none() -> None:
    assert wilson_interval(0, 0) == (None, None)


def test_wilson_all_failures_lower_bound_is_zero() -> None:
    low, high = wilson_interval(0, 10)
    assert low == 0.0
    assert high is not None and 0.27 < high < 0.29  # 经典值 0.2775


def test_wilson_all_successes_upper_bound_is_one() -> None:
    low, high = wilson_interval(10, 10)
    assert high == 1.0
    assert low is not None and 0.71 < low < 0.73  # 经典值 0.7225


def test_wilson_single_sample_stays_inside_unit_interval() -> None:
    low, high = wilson_interval(1, 1)
    assert low is not None and high is not None
    assert 0.0 < low < 1.0
    assert high == 1.0
    low0, high0 = wilson_interval(0, 1)
    assert low0 == 0.0
    assert high0 is not None and 0.0 < high0 < 1.0


def test_wilson_rejects_out_of_range_successes() -> None:
    with pytest.raises(ValueError):
        wilson_interval(3, 2)
    with pytest.raises(ValueError):
        wilson_interval(-1, 2)


def test_wilson_interval_contains_point_estimate() -> None:
    low, high = wilson_interval(37, 100)
    assert low is not None and high is not None
    assert low < 0.37 < high
    assert low < high


# --------------------------------------------------------------------- pass@k


def test_pass_at_k_handles_all_or_nothing() -> None:
    assert pass_at_k(5, 5, 1) == 1.0
    assert pass_at_k(5, 0, 1) == 0.0
    assert pass_at_k(3, 1, 1) == pytest.approx(1 / 3, abs=1e-6)


def test_pass_at_k_unbiased_estimator_value() -> None:
    # 1 - C(3,2)/C(5,2) = 1 - 3/10
    assert pass_at_k(5, 2, 2) == pytest.approx(0.7, abs=1e-6)


def test_pass_at_k_returns_none_when_k_exceeds_runs() -> None:
    assert pass_at_k(2, 1, 3) is None
    assert pass_at_k(0, 0, 1) is None
    assert pass_at_k(2, 1, 0) is None


def test_ratio_empty_is_none() -> None:
    assert ratio(0, 0) is None
    assert ratio(1, 4) == 0.25


# --------------------------------------------------------------------- 分类


def test_format_error_and_threshold_are_distinct() -> None:
    format_entry = _entry(codes=("MALFORMED_PATCH",))
    threshold_entry = _entry(codes=(THRESHOLD_CODE,))
    capability_entry = _entry(status="FAILED", visible=False)
    assert is_format_error(format_entry)
    assert not is_threshold_rejected(format_entry)
    assert is_threshold_rejected(threshold_entry)
    assert not is_format_error(threshold_entry)
    assert not is_format_error(capability_entry)
    assert not is_threshold_rejected(capability_entry)


def test_format_error_codes_cover_no_patch_and_malformed() -> None:
    assert FORMAT_ERROR_CODES == ("NO_PATCH", "MALFORMED_PATCH")


# --------------------------------------------------------------------- 汇总


def test_summary_counts_pass_at_k_and_failures() -> None:
    entries = [
        _entry("s1", codes=(), locate=True),
        _entry("s1", codes=(), locate=True),
        _entry("s2", codes=("MALFORMED_PATCH",), visible=False, status="FAILED", locate=None),
        _entry("s2", codes=(), visible=False, status="FAILED", locate=False),
    ]
    summary = summarize(entries)
    assert summary["runs"] == 4
    assert summary["samples"] == 2
    assert summary["fixed_runs"] == 2
    assert summary["fix_rate"] == 0.5
    assert summary["pass_at_1"] == pytest.approx(0.5, abs=1e-6)
    assert summary["pass_at_k"]["pass@1"] == pytest.approx(0.5, abs=1e-6)
    # s1 两跑全修好 → 1.0；s2 两跑全失败 → 0.0；均值 0.5
    assert summary["pass_at_k"]["pass@2"] == pytest.approx(0.5, abs=1e-6)
    assert summary["pass_at_k"]["pass@3"] is None
    assert summary["format_error_runs"] == 1
    assert summary["format_error_rate"] == 0.25
    assert summary["threshold_rejected_runs"] == 0
    assert summary["capability_failure_runs"] == 1
    assert summary["locate_hit_rate"] == pytest.approx(2 / 3, abs=1e-4)
    assert summary["locate_known_runs"] == 3
    assert summary["sample_any_fixed"] == 1
    assert summary["sample_any_fixed_rate"] == 0.5


def test_summary_threshold_rejection_is_separate_from_format_error() -> None:
    entries = [
        _entry("s1", codes=(THRESHOLD_CODE,), visible=False, status="FAILED"),
        _entry("s2", codes=(THRESHOLD_CODE, "MALFORMED_PATCH"), visible=False, status="FAILED"),
    ]
    summary = summarize(entries)
    assert summary["threshold_rejected_runs"] == 2
    assert summary["format_error_runs"] == 1
    assert summary["capability_failure_runs"] == 0
    assert summary["fix_rate"] == 0.0


def test_summary_hidden_overfit_rate() -> None:
    entries = [
        _entry("s1", visible=True, hidden=True),
        _entry("s2", visible=True, hidden=False),
        _entry("s3", visible=False, hidden=None, status="FAILED"),
    ]
    summary = summarize(entries)
    assert summary["hidden_overfit_runs"] == 1
    assert summary["hidden_overfit_rate"] == pytest.approx(0.5, abs=1e-6)
    assert summary["hidden_overfit_samples"] == ["s2"]
    assert summary["fixed_runs"] == 1


def test_hidden_overfit_excludes_runs_without_any_model_call() -> None:
    """rounds=0 且 llm_calls=0：可见测试本来就绿，隐藏失败是测试集盲区，不是过拟合。

    E2 的 fsm_full__ssscrazy_buggy1 就是这个形态：模型一个补丁都没产出，
    把它计入过拟合会把“测试集看不见该缺陷”写成“模型背答案”。
    """
    entries = [
        _entry("s1", visible=True, hidden=True),
        _entry("s2", visible=True, hidden=False),
        _entry("fsm::blind", visible=True, hidden=False, rounds=0, llm_calls=0),
    ]
    summary = summarize(entries)
    assert summary["hidden_overfit_runs"] == 1
    assert summary["hidden_overfit_rate"] == pytest.approx(0.5, abs=1e-6)
    assert summary["hidden_overfit_samples"] == ["s2"]
    # 分母必须可核对：可见通过 3 条里剔掉 1 条“没叫过模型”的
    assert summary["visible_pass_runs"] == 3
    assert summary["hidden_overfit_denominator"] == 2
    assert summary["visible_pass_without_llm_calls_runs"] == 1
    assert summary["visible_pass_without_llm_calls_samples"] == ["fsm::blind"]


def test_rounds_negative_one_is_unknown_not_no_model_call() -> None:
    """rounds=-1 是“工作流没产出摘要”，不能当成“没叫过模型”从分母里消失。"""
    entries = [
        _entry("s1", visible=True, hidden=False, rounds=-1, llm_calls=0),
    ]
    summary = summarize(entries)
    assert summary["visible_pass_without_llm_calls_runs"] == 0
    assert summary["hidden_overfit_denominator"] == 1
    assert summary["hidden_overfit_runs"] == 1


def test_unknown_runs_are_listed_and_evaluated_runs_excludes_them() -> None:
    entries = [
        _entry("s1", status="PASSED"),
        _entry("s2", status="UNKNOWN", rounds=-1, visible=False, hidden=None),
        _entry("s3", status="FAILED", visible=False, hidden=None),
    ]
    summary = summarize(entries)
    assert summary["unknown_runs"] == 1
    assert summary["unknown_samples"] == ["s2"]
    assert summary["evaluated_runs"] == 2
    # 历史口径保持不变：fix_rate 分母仍是 runs（含 UNKNOWN），只把它单列出来
    assert summary["runs"] == 3
    assert summary["fix_rate"] == pytest.approx(1 / 3, abs=1e-4)


def test_summary_by_stratum_and_operator() -> None:
    entries = [
        _entry("s1", stratum="counter", operator="boundary_pm1"),
        _entry("s2", stratum="shiftreg", operator="cond_negate", visible=False, status="FAILED"),
    ]
    summary = summarize(entries)
    assert summary["by_stratum"]["counter"]["fix_rate"] == 1.0
    assert summary["by_stratum"]["shiftreg"]["fix_rate"] == 0.0
    assert summary["by_operator"]["cond_negate"]["fixed_runs"] == 0


def test_parallel_fix_rate_excludes_threshold_rejected_runs() -> None:
    """并列口径：被 30% 阈值拒过的 run 出分母；主口径 fix_rate 一个数都不改。"""
    entries = [
        _entry("mutants::a", status="PASSED"),
        _entry(
            "mutants::b", status="FAILED", visible=False, hidden=None,
            codes=(THRESHOLD_CODE,),
        ),
        _entry(
            "mutants::c", status="FAILED", visible=False, hidden=None,
            codes=("SEARCH_NOT_FOUND",),
        ),
        _entry(
            "mutants::d", status="FAILED", visible=False, hidden=None,
            codes=(THRESHOLD_CODE,),
        ),
    ]
    summary = summarize(entries)

    assert summary["runs"] == 4
    assert summary["fix_rate"] == 0.25  # 主口径：分母仍是全部 run
    assert summary["threshold_rejected_runs"] == 2

    assert summary["fix_rate_excluding_threshold_denominator"] == 2
    assert summary["fix_rate_excluding_threshold_fixed_runs"] == 1
    assert summary["fix_rate_excluding_threshold"] == 0.5
    low, high = wilson_interval(1, 2)
    assert summary["fix_rate_excluding_threshold_wilson"] == {"low": low, "high": high}


def test_parallel_fix_rate_matches_main_when_no_threshold_rejection() -> None:
    """没有阈值拒单时两个口径必须相等（不能凭空造差异）。"""
    entries = [
        _entry("mutants::a", status="PASSED"),
        _entry(
            "mutants::b", status="FAILED", visible=False, hidden=None,
            codes=("SEARCH_NOT_FOUND",),
        ),
    ]
    summary = summarize(entries)
    assert summary["fix_rate_excluding_threshold"] == summary["fix_rate"]
    assert summary["fix_rate_excluding_threshold_denominator"] == summary["runs"]


def test_llm_elapsed_sums_only_known_values() -> None:
    """耗时求和只统计有值的 run；缺字段的 run 单列，不当 0。"""
    entries = [_entry("mutants::a"), _entry("mutants::b"), _entry("mutants::c")]
    entries[0]["llm_elapsed_s"] = 12.5
    entries[1]["llm_elapsed_s"] = 7.25
    summary = summarize(entries)
    assert summary["llm_elapsed_seconds"] == 19.75
    assert summary["llm_elapsed_known_runs"] == 2


def test_llm_elapsed_all_missing_is_none() -> None:
    summary = summarize([_entry("mutants::a")])
    assert summary["llm_elapsed_seconds"] is None
    assert summary["llm_elapsed_known_runs"] == 0


def test_summary_cost_uses_given_price_only() -> None:
    entries = [_entry(tokens_in=1_000_000, tokens_out=1_000_000)]
    assert summarize(entries)["cost_usd"] is None
    priced = summarize(entries, price={"input_per_mtok": 2.0, "output_per_mtok": 8.0})
    assert priced["cost_usd"] == pytest.approx(10.0, abs=1e-6)


def test_summary_empty_input() -> None:
    summary = summarize([])
    assert summary["runs"] == 0
    assert summary["fix_rate"] is None
    assert summary["pass_at_1"] is None
    assert summary["by_stratum"] == {}


# ------------------------------------------------------------- gate_blocked 双口径


def test_gate_blocked_excluded_from_fix_rate_and_reported() -> None:
    """结构性不可修样本不进 fix_rate 分母，但必须单列，并给出"算进去"的口径。"""
    entries = [
        _entry("s1", codes=()),                                     # 修好
        _entry("s2", status="FAILED", visible=False, codes=("INTERFACE_CHANGED",)),
        _entry(
            "cirfix::mux_4_1__kgoliya_buggy1",
            status="FAILED",
            visible=False,
            codes=("EDIT_RATIO_EXCEEDED",),
            gate_blocked="interface_gate: port_width",
        ),
    ]
    summary = summarize_with_gate_blocked(entries)

    # 默认口径：分母只算 2 个可修样本
    assert summary["runs"] == 2
    assert summary["fixed_runs"] == 1
    assert summary["fix_rate"] == 0.5
    assert summary["samples"] == 2
    # 单列块
    assert summary["gate_blocked_runs"] == 1
    assert summary["gate_blocked"]["samples"] == ["cirfix::mux_4_1__kgoliya_buggy1"]
    assert summary["gate_blocked"]["fixed_runs"] == 0
    assert summary["gate_blocked"]["excluded_from_fix_rate"] is True
    assert summary["gate_blocked"]["reasons"] == ["interface_gate: port_width"]
    # 含进去的口径：1/3
    assert summary["fix_rate_including_gate_blocked"] == pytest.approx(1 / 3, abs=1e-4)


def test_gate_blocked_rates_agree_when_sample_would_be_fixed() -> None:
    """两个口径用同一条"修好"判定：blocked 样本若真被修好，两边都计入分子。"""
    entries = [
        _entry("s1", codes=()),
        _entry("mux", codes=(), gate_blocked="interface_gate: port_width"),
    ]
    summary = summarize_with_gate_blocked(entries)
    assert summary["fix_rate"] == 1.0
    assert summary["fix_rate_including_gate_blocked"] == 1.0
    assert summary["gate_blocked"]["fixed_runs"] == 1


def test_no_gate_blocked_keeps_single_rate() -> None:
    """没有 blocked 样本时不额外造字段，避免下游把 0 当成"有样本"。"""
    summary = summarize_with_gate_blocked([_entry("s1", codes=())])
    assert summary["fix_rate"] == 1.0
    assert summary["gate_blocked_runs"] == 0
    assert "gate_blocked" not in summary
    assert "fix_rate_including_gate_blocked" not in summary


def test_gate_blocked_unknown_is_not_counted_as_unfixed() -> None:
    """UNKNOWN（录制缺失）是环境问题，不得当成"没修好"去压低修复率。"""
    entries = [
        _entry("s1", codes=()),
        _entry(
            "cirfix::mux_4_1__kgoliya_buggy1",
            status="UNKNOWN",
            visible=False,
            hidden=None,
            rounds=-1,
            codes=(),
            gate_blocked="interface_gate: port_width",
        ),
    ]
    summary = summarize_with_gate_blocked(entries)
    assert summary["fix_rate"] == 1.0
    # 分母只有 s1：UNKNOWN 不进"含"口径
    assert summary["fix_rate_including_gate_blocked"] == 1.0
    assert summary["gate_blocked"]["evaluated_runs"] == 0
    assert summary["gate_blocked"]["unknown_runs"] == 1
    assert summary["gate_blocked"]["unknown_samples"] == [
        "cirfix::mux_4_1__kgoliya_buggy1"
    ]


# ------------------------------------------ 修复机会 / 条件修复率（并列口径，只加不改）


def test_opportunity_rate_and_conditional_fix_rate() -> None:
    """阈值拒单的样本没拿到修复机会：主口径不动，机会率/条件修复率单列。"""
    entries = [
        _entry("s1", accepted=1),
        _entry(
            "s2",
            status="FAILED",
            visible=False,
            codes=(THRESHOLD_CODE,),
            accepted=0,
        ),
    ]
    summary = summarize(entries)
    assert summary["expected_samples"] == 2
    assert summary["opportunity_samples"] == 1
    assert summary["opportunity_rate"] == 0.5
    assert summary["opportunity_fixed_samples"] == 1
    assert summary["conditional_fix_rate"] == 1.0
    # 主口径一字不改
    assert summary["fix_rate"] == 0.5


def test_conditional_fix_rate_zero_when_opportunity_not_taken() -> None:
    entries = [
        _entry("s1", status="FAILED", visible=False, accepted=1),
        _entry("s2", accepted=0, codes=(THRESHOLD_CODE,), status="FAILED", visible=False),
    ]
    summary = summarize(entries)
    assert summary["opportunity_rate"] == 0.5
    assert summary["conditional_fix_rate"] == 0.0
    assert summary["fix_rate"] == 0.0


def test_opportunity_denominator_excludes_unknown_only_samples() -> None:
    """全部 run 都是 UNKNOWN 的样本是环境问题，不进“应修样本”分母。"""
    entries = [
        _entry("s1"),
        _entry("s2", status="UNKNOWN", rounds=-1, llm_calls=0, hidden=None, accepted=0),
    ]
    summary = summarize(entries)
    assert summary["expected_samples"] == 1
    assert summary["opportunity_rate"] == 1.0
    assert summary["conditional_fix_rate"] == 1.0


def test_fixed_without_patch_is_listed_not_counted_as_opportunity() -> None:
    """可见测试本来就绿（rounds=0、无补丁）的样本单列，不当作“拿到修复机会”。"""
    entries = [_entry("s1", accepted=0, rounds=0, llm_calls=0)]
    summary = summarize(entries)
    assert summary["opportunity_samples"] == 0
    assert summary["opportunity_rate"] == 0.0
    assert summary["conditional_fix_rate"] is None
    assert summary["opportunity_without_patch_fixed_samples"] == ["s1"]
    assert summary["fix_rate"] == 1.0


def test_threshold_audit_counts_patches_by_math_and_sample() -> None:
    patches = (
        {
            "code": THRESHOLD_CODE,
            "changed": 2,
            "total": 6,
            "floor": 2,
            "ratio": 0.3333,
            "floor_ratio": 0.3333,
            "math": "impossible",
            "response_chars": 100,
            "debug_round": 1,
        },
        {
            "code": THRESHOLD_CODE,
            "changed": 4,
            "total": 20,
            "floor": 2,
            "ratio": 0.2,
            "floor_ratio": 0.1,
            "math": "floor_ok",
            "response_chars": 100,
            "debug_round": 2,
        },
    )
    entries = [
        _entry(
            "s1",
            status="FAILED",
            visible=False,
            codes=(THRESHOLD_CODE,),
            accepted=0,
            threshold_patches=patches,
        ),
        _entry("s2"),
    ]
    summary = summarize(entries)
    assert summary["threshold_rejected_samples"] == ["s1"]
    assert summary["threshold_rejected_sample_rate"] == 0.5
    assert summary["threshold_patches"] == 2
    assert summary["threshold_patches_impossible"] == 1
    assert summary["threshold_patches_floor_ok"] == 1
    assert summary["threshold_patches_unknown"] == 0
    assert summary["threshold_patches_by_sample"] == {"s1": 2}
    assert summary["threshold_patch_details"][0]["sample_id"] == "s1"
    # 样本级仍与旧的 threshold_rejected_runs 对齐
    assert summary["threshold_rejected_runs"] == 1


def test_threshold_audit_old_results_have_zero_patches_but_keep_samples() -> None:
    """旧结果没有 threshold_patches 字段：补丁级计数为 0，样本级仍可统计。"""
    entries = [
        _entry("s1", status="FAILED", visible=False, codes=(THRESHOLD_CODE,), accepted=0)
    ]
    summary = summarize(entries)
    assert summary["threshold_rejected_samples"] == ["s1"]
    assert summary["threshold_patches"] == 0
    assert summary["threshold_patches_unknown"] == 0
