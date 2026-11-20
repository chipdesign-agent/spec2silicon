"""golden 语义表 ↔ spec.yaml ↔ cocotb 测试的对照检查（Phase 3.5 D）。

三份东西必须互相对得上，任何一处漂移都要在这里暴露：

1. ``AGENTS.md``「FIFO Golden 语义」→ 本文件的 :data:`GOLDEN_REQUIREMENTS` /
   :data:`GOLDEN_CORNER_CASES`（手工抄写的对照表，改语义必须先改这里）；
2. ``examples/fifo/spec.yaml`` → 必须逐条命中对照表的关键词（不允许被悄悄改写）；
3. ``examples/fifo/verification/fifo_test.py`` → 表里声明的覆盖用例必须真实存在，
   并且 ``EXPECTED_TEST_COUNT`` 必须等于 ``@cocotb.test()`` 函数个数。

本文件只读文件内容，不 import cocotb（单元测试环境没有它），也不改任何测试文件。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from app.agent.spec_source import (
    FIFO_CORNER_IDS,
    FIFO_GOLDEN_PARAMETERS,
    FIFO_REQUIREMENT_IDS,
    load_spec_yaml,
    validate_fifo_golden,
)
from app.models.specification import DesignSpec, FifoParameters

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"
SPEC_PATH = EXAMPLE_DIR / "spec.yaml"
TESTBENCH_PATH = EXAMPLE_DIR / "verification" / "fifo_test.py"
REFERENCE_MODEL_PATH = REPO_ROOT / "app" / "models" / "reference" / "fifo_model.py"
RTL_PATH = EXAMPLE_DIR / "rtl" / "fifo.sv"

ID_PATTERN = re.compile(r"(FR-\d{3}|CC-\d{3})")

#: FR id → (必须出现在 statement 里的关键语义片段, 覆盖它的 cocotb 用例名)
GOLDEN_REQUIREMENTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "FR-001": (
        ("读/写指针各 4 位", "count 5 位"),
        ("test_wrap_around_multiple_rounds",),
    ),
    "FR-002": (
        ("full = (count == DEPTH)", "empty = (count == 0)", "count 寄存器直接产生"),
        ("test_full_flag_and_overflow_write", "test_random_against_reference_model"),
    ),
    "FR-003": (
        ("寄存器输出", "非 FWFT", "保持原值"),
        ("test_write_then_read_preserves_order", "test_read_when_empty_holds_dout"),
    ),
    "FR-004": (
        ("wr_en && !full", "不覆盖", "不报错"),
        ("test_full_flag_and_overflow_write",),
    ),
    "FR-005": (
        ("rd_en && !empty", "保持"),
        ("test_read_when_empty_holds_dout",),
    ),
    "FR-006": (
        ("非空非满", "count 不变"),
        ("test_simultaneous_read_write",),
    ),
    "FR-007": (
        ("为空", "只写发生", "读被忽略"),
        ("test_simultaneous_read_write",),
    ),
    "FR-008": (
        ("为满", "只读发生", "写被忽略"),
        ("test_simultaneous_read_write",),
    ),
    "FR-009": (
        ("复位优先", "dout=0", "empty=1", "full=0"),
        ("test_reset_behavior",),
    ),
}

#: CC id → ((condition 关键词), (expected 关键词), 覆盖它的 cocotb 用例名)
GOLDEN_CORNER_CASES: dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {
    "CC-001": (("full=1", "wr_en=1"), ("忽略", "不覆盖"), ("test_full_flag_and_overflow_write",)),
    "CC-002": (("empty=1", "rd_en=1"), ("忽略", "保持原值"), ("test_read_when_empty_holds_dout",)),
    "CC-003": (("empty=1", "同周期"), ("只写", "dout 不变"), ("test_simultaneous_read_write",)),
    "CC-004": (
        ("full=1", "同周期"),
        ("只读", "count 变为 DEPTH-1"),
        ("test_simultaneous_read_write",),
    ),
    "CC-005": (
        ("非空非满", "同周期"),
        ("读写都发生", "count 不变"),
        ("test_simultaneous_read_write",),
    ),
    "CC-006": (("多轮",), ("回绕", "顺序一致"), ("test_wrap_around_multiple_rounds",)),
    "CC-007": (("rst=1", "wr_en=1"), ("复位优先", "count=0", "dout=0"), ("test_reset_behavior",)),
    "CC-008": (("背靠背", "DEPTH"), ("full=1", "忽略"), ("test_full_flag_and_overflow_write",)),
    "CC-009": (("复位后立即读",), ("dout=0",), ("test_reset_behavior",)),
    "CC-010": (
        ("满后先读一笔再写一笔",),
        ("重新被接受", "full 恢复 1"),
        ("test_full_flag_and_overflow_write",),
    ),
}


def _cocotb_tests() -> dict[str, str]:
    """解析测试文件，取 ``{用例函数名: docstring}``（不 import cocotb）。"""
    tree = ast.parse(TESTBENCH_PATH.read_text(encoding="utf-8"), filename=str(TESTBENCH_PATH))
    tests: dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_cocotb_test = any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr == "test"
            for decorator in node.decorator_list
        )
        if is_cocotb_test:
            tests[node.name] = ast.get_docstring(node) or ""
    return tests


def _testbench_constant(name: str) -> int:
    """从测试文件里取一个整型常量（同样不 import cocotb）。"""
    tree = ast.parse(TESTBENCH_PATH.read_text(encoding="utf-8"), filename=str(TESTBENCH_PATH))
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id == name:
                return int(ast.literal_eval(node.value))
    raise AssertionError(f"测试文件里找不到常量 {name}")


@pytest.fixture(scope="module")
def spec() -> DesignSpec:
    return load_spec_yaml(SPEC_PATH)


@pytest.fixture(scope="module")
def cocotb_tests() -> dict[str, str]:
    return _cocotb_tests()


def test_spec_ids_are_exactly_the_golden_set(spec: DesignSpec):
    assert tuple(req.id for req in spec.functional_requirements) == FIFO_REQUIREMENT_IDS
    assert tuple(case.id for case in spec.corner_cases) == FIFO_CORNER_IDS
    assert spec.parameters == FIFO_GOLDEN_PARAMETERS
    # 复用生产代码里的守卫：语义表不完整时这里也必须失败
    validate_fifo_golden(spec)


@pytest.mark.parametrize("requirement_id", sorted(GOLDEN_REQUIREMENTS))
def test_requirement_statement_matches_golden_table(spec: DesignSpec, requirement_id: str):
    fragments, _ = GOLDEN_REQUIREMENTS[requirement_id]
    statement = spec.requirement(requirement_id).statement
    missing = [fragment for fragment in fragments if fragment not in statement]
    assert not missing, f"{requirement_id} 与 golden 语义表不一致，缺少片段: {missing}"


@pytest.mark.parametrize("corner_id", sorted(GOLDEN_CORNER_CASES))
def test_corner_case_matches_golden_table(spec: DesignSpec, corner_id: str):
    condition_fragments, expected_fragments, _ = GOLDEN_CORNER_CASES[corner_id]
    case = next(item for item in spec.corner_cases if item.id == corner_id)
    missing_condition = [f for f in condition_fragments if f not in case.condition]
    missing_expected = [f for f in expected_fragments if f not in case.expected]
    assert not missing_condition, f"{corner_id}.condition 缺少片段: {missing_condition}"
    assert not missing_expected, f"{corner_id}.expected 缺少片段: {missing_expected}"


def test_every_golden_item_points_at_a_real_cocotb_test(cocotb_tests: dict[str, str]):
    known = set(cocotb_tests)
    referenced: set[str] = set()
    for requirement_id, (_, covering) in GOLDEN_REQUIREMENTS.items():
        missing = [name for name in covering if name not in known]
        assert not missing, f"{requirement_id} 声明的覆盖用例不存在: {missing}"
        referenced.update(covering)
    for corner_id, (_, _, covering) in GOLDEN_CORNER_CASES.items():
        missing = [name for name in covering if name not in known]
        assert not missing, f"{corner_id} 声明的覆盖用例不存在: {missing}"
        referenced.update(covering)
    orphans = sorted(known - referenced)
    assert not orphans, f"这些用例没有任何 golden 条目声明覆盖它（无法证明它测什么）: {orphans}"


def test_expected_test_count_matches_decorated_functions(cocotb_tests: dict[str, str]):
    assert len(cocotb_tests) == 7, f"@cocotb.test 函数个数变了: {sorted(cocotb_tests)}"
    assert _testbench_constant("EXPECTED_TEST_COUNT") == len(cocotb_tests)


def test_docstrings_only_mention_known_golden_ids(cocotb_tests: dict[str, str]):
    known = set(FIFO_REQUIREMENT_IDS) | set(FIFO_CORNER_IDS)
    for name, docstring in cocotb_tests.items():
        mentioned = set(ID_PATTERN.findall(docstring))
        unknown = sorted(mentioned - known)
        assert not unknown, f"{name} 的 docstring 引用了不存在的 golden 条目: {unknown}"


def test_reference_model_never_reads_the_rtl():
    """红线 4：Reference Model 独立实现，不得从 RTL 或示例目录读任何东西。"""
    source = REFERENCE_MODEL_PATH.read_text(encoding="utf-8")
    for forbidden in ("fifo.sv", "rtl/", "read_text(", "open("):
        assert forbidden not in source, f"Reference Model 出现了与 RTL 耦合的痕迹: {forbidden!r}"


def test_golden_rtl_declares_every_requirement_in_its_header():
    """golden RTL 必须逐条点名 FR（顶部总览或行内注释均可）。

    允许缩写写法：``FR-006/007/008`` 也算同时声明了三条。
    """
    source = RTL_PATH.read_text(encoding="utf-8")
    declared: set[str] = set()
    for group in re.findall(r"FR-(\d{3}(?:/\d{3})*)", source):
        declared.update(f"FR-{part}" for part in group.split("/"))
    missing = [rid for rid in FIFO_REQUIREMENT_IDS if rid not in declared]
    assert not missing, f"golden RTL 注释里没有说明这些需求: {missing}"


def test_fifo_parameters_reject_non_power_of_two_depth():
    assert FifoParameters(data_width=8, depth=16).pointer_width == 4
    assert FifoParameters(data_width=8, depth=16).count_width == 5
    with pytest.raises(ValueError):
        FifoParameters(depth=15)