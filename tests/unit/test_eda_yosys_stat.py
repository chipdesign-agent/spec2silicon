"""Yosys ``stat`` 报告解析合同测试。

真实来源：cda-eda:phase12-demo 内 Yosys 0.68+post 对 examples/fifo 的实跑输出
（run-20261213T124412Z-bb23406767d2415693f2cf7be1c31d1f，stat.rpt sha256:fe636b64…）。
红线：cell 总数与分类明细、面积行必须互相自洽，任何不完整或歧义统计一律拒绝。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.errors import ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.tools.eda.yosys import parse_stat

FIXTURE = Path(__file__).parents[1] / "fixtures/synth/yosys-0.68/fifo-stat.rpt"
REAL_STAT = FIXTURE.read_text("utf-8")

REAL_CELLS = 553
REAL_AREA = 12023.5752
REAL_TYPES = {
    "sg13g2_a21o_1": 2, "sg13g2_a21oi_1": 67, "sg13g2_a221oi_1": 31, "sg13g2_a22oi_1": 12,
    "sg13g2_and2_1": 4, "sg13g2_and3_1": 2, "sg13g2_dfrbpq_1": 149, "sg13g2_inv_1": 31,
    "sg13g2_mux2_1": 110, "sg13g2_nand2_1": 12, "sg13g2_nand2b_1": 7, "sg13g2_nand3_1": 16,
    "sg13g2_nor2_1": 29, "sg13g2_nor2b_1": 12, "sg13g2_nor3_1": 6, "sg13g2_nor4_1": 3,
    "sg13g2_o21ai_1": 51, "sg13g2_or2_1": 2, "sg13g2_or4_1": 2, "sg13g2_xnor2_1": 3,
    "sg13g2_xor2_1": 2,
}


def _ref(text: str) -> ArtifactRef:
    return ArtifactRef(
        run_id="p12-stat-contract", name="stat_rpt", version=1, filename="stat.rpt",
        checksum="sha256:" + "a" * 64, size_bytes=len(text.encode()), media_type="text/plain",
        kind=ArtifactKind.BACKEND,
    )


def test_real_three_column_report_yields_counts_and_area() -> None:
    metrics = parse_stat(REAL_STAT, top="fifo")
    assert metrics["cells"] == REAL_CELLS
    assert metrics["cell_types"] == REAL_TYPES
    assert sum(REAL_TYPES.values()) == REAL_CELLS
    assert metrics["area"] == pytest.approx(REAL_AREA)
    assert metrics["area_unit"] == "liberty_area_unit"


def test_every_metric_carries_a_line_pointer_into_the_native_report() -> None:
    ref = _ref(REAL_STAT)
    metrics = parse_stat(REAL_STAT, ref, top="fifo")
    lines = REAL_STAT.splitlines()
    assert metrics["evidence"]["cells"].line == 15
    assert metrics["evidence"]["area"].line == 38
    assert metrics["evidence"]["cell_types.sg13g2_dfrbpq_1"].line == 22
    for key, evidence in metrics["evidence"].items():
        assert evidence.artifact == ref
        assert evidence.text == lines[evidence.line - 1], key
    assert len(metrics["evidence"]) == len(REAL_TYPES) + 2


def test_missing_detail_row_is_rejected_instead_of_undercounting() -> None:
    truncated = REAL_STAT.replace("      149  7.3E+03   sg13g2_dfrbpq_1\n", "")
    assert truncated != REAL_STAT
    with pytest.raises(ConfigurationError, match="总数与分类明细不一致"):
        parse_stat(truncated, top="fifo")


def test_area_column_without_module_area_row_is_rejected() -> None:
    partial = "=== fifo ===\n        2     10.0 cells\n        1      5.0 dffx\n        1      5.0 inv\n"
    with pytest.raises(ConfigurationError, match="没有模块面积行"):
        parse_stat(partial, top="fifo")


def test_two_module_sections_are_rejected_as_ambiguous() -> None:
    nested = REAL_STAT + "\n=== fifo_core ===\n        1      1.0 cells\n        1      1.0 inv\n"
    with pytest.raises(ConfigurationError, match="不是唯一的指定 top"):
        parse_stat(nested, top="fifo")


@pytest.mark.parametrize(("report", "expected"), [
    # 旧版 Yosys：`Number of cells:` + `cell_type count`
    ("=== fifo ===\n   Number of cells: 2\n     \\DFF 1\n     $mux 1\n", {"DFF": 1, "$mux": 1}),
    # Yosys 0.68 不带 -liberty 的真实两列形态（同一次实跑：459 cells / 10 $_ANDNOT_ …）
    ("=== fifo ===\n        2 cells\n        1 DFF\n        1 $mux\n", {"DFF": 1, "$mux": 1}),
])
def test_historical_and_area_free_forms_still_parse(report: str, expected: dict) -> None:
    metrics = parse_stat(report, top="fifo")
    assert (metrics["cells"], metrics["cell_types"], metrics["area"]) == (2, expected, None)


def test_repeated_cell_count_rows_are_rejected_as_ambiguous() -> None:
    """同名模块出现两行 cell 总数时无法判定权威值，必须报错而不是挑一行。"""
    doubled = REAL_STAT.replace(
        "      553  1.2E+04 cells", "      553  1.2E+04 cells\n      553  1.2E+04 cells", 1)
    assert doubled != REAL_STAT
    with pytest.raises(ConfigurationError, match="总数与分类明细不一致"):
        parse_stat(doubled, top="fifo")
