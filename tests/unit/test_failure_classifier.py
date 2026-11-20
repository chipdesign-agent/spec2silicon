"""Phase 5.5 / C 与 E 项：失败归因规则的单元测试。

规则必须确定性：同一份证据永远得到同一个类别；证据不足时给 UNKNOWN 而不是猜。
真实运行证据（8 个可修复样本 + 3 个负例）见 ``out/BENCH_DEBUG.json``。
"""

from __future__ import annotations

import pytest

from app.agent.failure_classifier import ControlRun, classify_failure

RTL = "simulation_mismatch"


def test_tool_error_is_environment_and_never_touches_rtl() -> None:
    result = classify_failure(failure_kind="tool_error", tests=0)
    assert result.category == "ENVIRONMENT"
    assert "不改 RTL" in result.reason


def test_zero_tests_is_environment_even_without_tool_error() -> None:
    """仿真没跑到任何用例 = 结论不可用，归类环境问题而不是 RTL 缺陷。"""
    assert classify_failure(failure_kind=RTL, tests=0).category == "ENVIRONMENT"


def test_failing_control_means_testbench_is_wrong() -> None:
    control = ControlRun(ran=True, passed=False, detail="golden RTL: tests=1 failures=1")
    result = classify_failure(failure_kind=RTL, tests=7, control=control)
    assert result.category == "TESTBENCH"
    assert "golden" in result.reason


def test_control_without_results_is_unknown() -> None:
    control = ControlRun(ran=False, passed=False, detail="没有 results.xml")
    assert classify_failure(failure_kind=RTL, tests=7, control=control).category == "UNKNOWN"


def test_passing_control_keeps_rtl_logic() -> None:
    control = ControlRun(ran=True, passed=True, detail="golden RTL: tests=7 failures=0")
    assert classify_failure(failure_kind=RTL, tests=7, control=control).category == "RTL_LOGIC"


def test_all_rejections_about_interface() -> None:
    codes = ("INTERFACE_CHANGED", "INTERFACE_CHANGED")
    result = classify_failure(failure_kind=RTL, tests=7, rejection_codes=codes)
    assert result.category == "INTERFACE"
    assert "2" in result.reason


def test_mixed_rejections_fall_back_to_rtl_logic() -> None:
    """只有"全部"拒绝都指向接口才是 INTERFACE；混入别的拒绝说明还没定论。"""
    codes = ("INTERFACE_CHANGED", "SEARCH_NOT_UNIQUE")
    assert classify_failure(failure_kind=RTL, tests=7, rejection_codes=codes).category == (
        "RTL_LOGIC"
    )


def test_no_rejections_is_rtl_logic() -> None:
    assert classify_failure(failure_kind=RTL, tests=7).category == "RTL_LOGIC"


def test_interface_violation_without_any_patch_attempt() -> None:
    """模型连补丁都没给出（NO_PATCH），但当前 RTL 的端口已违反契约 → 仍判 INTERFACE。"""
    result = classify_failure(
        failure_kind=RTL,
        tests=7,
        rejection_codes=("NO_PATCH", "NO_PATCH"),
        interface_violation=True,
    )
    assert result.category == "INTERFACE"
    assert "interface_contract" in result.reason


def test_environment_has_priority_over_control() -> None:
    """环境坏掉时对照运行本身也不可信，必须优先报 ENVIRONMENT。"""
    control = ControlRun(ran=True, passed=False, detail="golden 也失败")
    assert (
        classify_failure(failure_kind="tool_error", tests=0, control=control).category
        == "ENVIRONMENT"
    )


@pytest.mark.parametrize(
    ("control", "codes", "expected"),
    [
        (None, (), "RTL_LOGIC"),
        (ControlRun(ran=True, passed=False), (), "TESTBENCH"),
        (ControlRun(ran=True, passed=True), ("INTERFACE_CHANGED",), "INTERFACE"),
    ],
)
def test_same_evidence_same_category(control, codes, expected) -> None:
    """纯函数：同样输入重复调用必须一致（报告可以重复计算）。"""
    for _ in range(3):
        assert (
            classify_failure(
                failure_kind=RTL, tests=7, control=control, rejection_codes=codes
            ).category
            == expected
        )
