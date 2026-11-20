"""Phase 5.5：行级补丁的确定性应用与校验（含恶意补丁样本）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.debug_policy import strip_bug_hints_with_map
from app.agent.patches import (
    PatchRejected,
    PortSpec,
    apply_hunks,
    apply_model_patch,
    check_interface_unchanged,
    contract_from_spec,
    extract_interface,
    parse_patch,
    resolve_width_bits,
)
from app.agent.spec_source import load_spec_yaml
from app.models.specification import DesignSpec

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "examples" / "fifo"
SPEC = load_spec_yaml(EXAMPLE / "spec.yaml")
GOLDEN = (EXAMPLE / "rtl" / "fifo.sv").read_text(encoding="utf-8")
BUG = (EXAMPLE / "bugs" / "bug_full_off_by_one.sv").read_text(encoding="utf-8")

BUG_FULL_LINE = "    assign full  = (count == CNT_W'(DEPTH - 1));"
FIXED_FULL_LINE = "    assign full  = (count == CNT_W'(DEPTH));"


def _block(search: str, replace: str) -> str:
    return f"<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"


def _patch(*pairs: tuple[str, str]) -> str:
    return "\n".join(_block(search, replace) for search, replace in pairs)


# --------------------------------------------------------------------------- 解析


def test_parse_single_hunk_with_fence() -> None:
    parsed = parse_patch("```diff\n" + _block("a\nb", "a\nc") + "```\n")

    assert len(parsed.hunks) == 1
    assert parsed.hunks[0].search == "a\nb"
    assert parsed.hunks[0].replace == "a\nc"
    assert parsed.file_hint is None


def test_parse_records_file_hint() -> None:
    parsed = parse_patch("*** FILE: fifo.sv\n" + _block("a", "b"))
    assert parsed.file_hint == "fifo.sv"


def test_parse_rejects_missing_divider() -> None:
    text = "<<<<<<< SEARCH\na\n>>>>>>> REPLACE\n"
    with pytest.raises(PatchRejected) as excinfo:
        parse_patch(text)
    assert excinfo.value.code == "MALFORMED_PATCH"


def test_parse_rejects_missing_replace_marker() -> None:
    text = "<<<<<<< SEARCH\na\n=======\nb\n"
    with pytest.raises(PatchRejected) as excinfo:
        parse_patch(text)
    assert excinfo.value.code == "MALFORMED_PATCH"


def test_parse_rejects_empty_search() -> None:
    text = "<<<<<<< SEARCH\n=======\nb\n>>>>>>> REPLACE\n"
    with pytest.raises(PatchRejected) as excinfo:
        parse_patch(text)
    assert excinfo.value.code == "MALFORMED_PATCH"


def test_parse_rejects_no_patch_at_all() -> None:
    with pytest.raises(PatchRejected) as excinfo:
        parse_patch("我修好了，但是不贴补丁。")
    assert excinfo.value.code == "NO_PATCH"


def test_parse_rejects_too_many_hunks() -> None:
    text = _patch(("a", "b"), ("c", "d"), ("e", "f"))
    with pytest.raises(PatchRejected) as excinfo:
        parse_patch(text, max_hunks=2)
    assert excinfo.value.code == "TOO_MANY_HUNKS"


# --------------------------------------------------------------------------- 唯一匹配


def test_search_must_exist() -> None:
    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(BUG, parse_patch(_block("这段文字不存在", "x")).hunks)
    assert excinfo.value.code == "SEARCH_NOT_FOUND"


def test_search_must_be_unique() -> None:
    # 构造一处重复内容：无法唯一确定要改哪一行，必须拒绝（不做模糊匹配）
    source = "module m;\n    a;\n    a;\nendmodule\n"
    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(source, parse_patch(_block("    a;", "    b;")).hunks)
    assert excinfo.value.code == "SEARCH_NOT_UNIQUE"
    assert "命中" in excinfo.value.detail


# --------------------------------------------------------------------------- 最小 Patch 与占比


def test_minimal_fix_is_applied_and_line_reported() -> None:
    application = apply_hunks(BUG, parse_patch(_block(BUG_FULL_LINE, FIXED_FULL_LINE)).hunks)

    assert application.touched == ((32, 32),)
    assert application.hunks == 1
    assert application.changed_lines == 2
    assert application.total_lines == len(BUG.splitlines())
    assert application.edit_ratio < 0.05
    assert FIXED_FULL_LINE in application.text
    assert BUG_FULL_LINE not in application.text
    # 除目标行外逐字节不变
    before = BUG.splitlines()
    after = application.text.splitlines()
    assert before[:31] == after[:31]
    assert before[33:] == after[33:]


def test_whole_module_rewrite_is_rejected() -> None:
    """把整个文件当 SEARCH 再整体换掉 = 整模块重写，两套口径都必须拒绝（E1.7）。

    strict（v1）：``EDIT_RATIO_EXCEEDED``；soft（默认）：``REWRITE_SUSPECTED``。
    """
    replacement = BUG.replace(BUG_FULL_LINE, FIXED_FULL_LINE).replace(
        "// BUG：提前判定为满", "// fixed"
    )
    hunks = parse_patch(_block(BUG.rstrip("\n"), replacement.rstrip("\n"))).hunks

    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(BUG, hunks, contract_mode="strict")
    assert excinfo.value.code == "EDIT_RATIO_EXCEEDED"
    assert "整模块重写" in excinfo.value.message

    with pytest.raises(PatchRejected) as soft_exc:
        apply_hunks(BUG, hunks, contract_mode="soft")
    assert soft_exc.value.code == "REWRITE_SUSPECTED"
    assert soft_exc.value.baseline_lines == len(BUG.splitlines())
    assert soft_exc.value.changed_lines == 2 * len(BUG.splitlines())
    feedback = soft_exc.value.as_feedback()
    assert feedback.startswith("PATCH_REJECTED: REWRITE_SUSPECTED")
    assert "双向计行" in feedback


def test_strict_edit_ratio_threshold_is_configurable() -> None:
    """v1 的 30%/自定义阈值只在 strict 下生效（E1.7 逐项复现）。"""
    hunks = parse_patch(_block(BUG_FULL_LINE, FIXED_FULL_LINE)).hunks

    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(BUG, hunks, max_edit_ratio=0.001, contract_mode="strict")
    assert excinfo.value.code == "EDIT_RATIO_EXCEEDED"

    application = apply_hunks(BUG, hunks, max_edit_ratio=0.30, contract_mode="strict")
    assert FIXED_FULL_LINE in application.text
    assert application.contract_mode == "strict"
    assert application.contract_version == "1.0"

    # soft：同样的 max_edit_ratio=0.001 不再构成拒绝理由
    soft_application = apply_hunks(BUG, hunks, max_edit_ratio=0.001, contract_mode="soft")
    assert FIXED_FULL_LINE in soft_application.text
    assert soft_application.contract_mode == "soft"
    assert soft_application.contract_version == "2.0"


def test_unchanged_patch_is_rejected() -> None:
    with pytest.raises(PatchRejected) as excinfo:
        apply_hunks(BUG, parse_patch(_block(BUG_FULL_LINE, BUG_FULL_LINE)).hunks)
    assert excinfo.value.code == "UNCHANGED"


# --------------------------------------------------------------------------- 文件白名单


def test_file_hint_naming_testbench_is_rejected() -> None:
    response = "*** FILE: verification/fifo_test.py\n" + _block(BUG_FULL_LINE, FIXED_FULL_LINE)
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG, response=response, spec=SPEC, rtl_name="bug_full_off_by_one.sv"
        )
    assert excinfo.value.code == "FILE_NOT_ALLOWED"


def test_patch_body_mentioning_testbench_is_rejected() -> None:
    response = _block(BUG_FULL_LINE, FIXED_FULL_LINE + "  // 见 fifo_test.py")
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG, response=response, spec=SPEC, rtl_name="bug_full_off_by_one.sv"
        )
    assert excinfo.value.code == "FILE_NOT_ALLOWED"
    assert "fifo_test.py" in excinfo.value.detail


def test_patch_body_mentioning_reference_model_is_rejected() -> None:
    response = _block(BUG_FULL_LINE, FIXED_FULL_LINE + "  // 对齐 fifo_model.py")
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG, response=response, spec=SPEC, rtl_name="bug_full_off_by_one.sv"
        )
    assert excinfo.value.code == "FILE_NOT_ALLOWED"


# --------------------------------------------------------------------------- 接口契约


def test_port_width_change_is_rejected() -> None:
    response = _block(
        "    output logic [DATA_WIDTH-1:0] dout,",
        "    output logic [DATA_WIDTH:0]   dout,",
    )
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG, response=response, spec=SPEC, rtl_name="bug_full_off_by_one.sv"
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"


def test_adding_port_is_rejected() -> None:
    response = _block(
        "    output logic                  empty\n",
        "    output logic                  empty,\n    output logic                  almost_full\n",
    )
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG, response=response, spec=SPEC, rtl_name="bug_full_off_by_one.sv"
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"


def test_removing_port_is_rejected() -> None:
    response = _block("    input  logic                  rd_en,\n", "")
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG, response=response, spec=SPEC, rtl_name="bug_full_off_by_one.sv"
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"


def test_parameter_default_change_is_rejected() -> None:
    response = _block("    parameter int DEPTH      = 16", "    parameter int DEPTH      = 8")
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG, response=response, spec=SPEC, rtl_name="bug_full_off_by_one.sv"
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"


def test_module_rename_is_rejected() -> None:
    response = _block("module fifo #(", "module fifo2 #(")
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG, response=response, spec=SPEC, rtl_name="bug_full_off_by_one.sv"
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"


def test_port_direction_change_is_rejected() -> None:
    response = _block(
        "    output logic                  full,",
        "    input  logic                  full,",
    )
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=BUG, response=response, spec=SPEC, rtl_name="bug_full_off_by_one.sv"
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"


# --------------------------------------------------------------------------- 契约解析


def test_extract_interface_from_golden() -> None:
    interface = extract_interface(GOLDEN)

    assert interface.name == "fifo"
    assert [port.name for port in interface.ports] == [
        "clk",
        "rst",
        "wr_en",
        "rd_en",
        "din",
        "dout",
        "full",
        "empty",
    ]
    assert dict(interface.parameters) == {"DATA_WIDTH": "8", "DEPTH": "16"}
    contract_from_spec(SPEC).check(interface)  # 不抛异常即通过


def test_contract_rejects_wrong_width_in_spec() -> None:
    """规格若把 din 写成 16 位，golden 的 ``[DATA_WIDTH-1:0]``（8 位）就该被拒。"""
    payload = SPEC.model_dump(mode="json")
    for port in payload["ports"]:
        if port["name"] == "din":
            port["width"] = 16
    wrong = DesignSpec.model_validate(payload)
    with pytest.raises(PatchRejected) as excinfo:
        contract_from_spec(wrong).check(extract_interface(GOLDEN))
    assert excinfo.value.code == "INTERFACE_CHANGED"
    assert "位宽" in excinfo.value.message


def test_contract_rejects_wrong_parameter_value() -> None:
    payload = SPEC.model_dump(mode="json")
    payload["parameters"]["DATA_WIDTH"] = 16
    wrong = DesignSpec.model_validate(payload)
    with pytest.raises(PatchRejected) as excinfo:
        contract_from_spec(wrong).check(extract_interface(GOLDEN))
    assert excinfo.value.code == "INTERFACE_CHANGED"
    assert "参数默认值" in excinfo.value.message


def test_contract_rejects_missing_port() -> None:
    payload = SPEC.model_dump(mode="json")
    payload["ports"] = [port for port in payload["ports"] if port["name"] != "empty"]
    reduced = DesignSpec.model_validate(payload)
    with pytest.raises(PatchRejected) as excinfo:
        contract_from_spec(reduced).check(extract_interface(GOLDEN))
    assert excinfo.value.code == "INTERFACE_CHANGED"


@pytest.mark.parametrize(
    ("width", "params", "expected"),
    [
        ("1", {}, 1),
        ("[7:0]", {}, 8),
        ("[DATA_WIDTH-1:0]", {"DATA_WIDTH": "8"}, 8),
        ("[DEPTH-1 : 0]", {"DEPTH": "16"}, 16),
        ("[W-1:0]", {}, None),
        ("[DATA_WIDTH/2-1:0]", {"DATA_WIDTH": "8"}, None),
    ],
)
def test_resolve_width_bits(width: str, params: dict[str, str], expected: int | None) -> None:
    assert resolve_width_bits(width, params) == expected


def test_interface_difference_reports_detail() -> None:
    before = extract_interface(GOLDEN)
    after = extract_interface(
        GOLDEN.replace("output logic [DATA_WIDTH-1:0] dout", "output logic [7:0] dout")
    )
    with pytest.raises(PatchRejected) as excinfo:
        check_interface_unchanged(before, after)
    assert excinfo.value.code == "INTERFACE_CHANGED"
    assert "端口" in excinfo.value.message


# --------------------------------------------------------------------------- 行号映射


def test_line_map_reports_original_line_numbers() -> None:
    visible, line_map = strip_bug_hints_with_map(BUG)
    assert len(visible.splitlines()) == len(line_map)
    assert "BUG" not in visible

    application = apply_hunks(
        visible,
        parse_patch(_block(BUG_FULL_LINE, FIXED_FULL_LINE)).hunks,
        total_lines=len(BUG.splitlines()),
        line_map=line_map,
    )

    assert application.touched == ((32, 32),)
    assert application.total_lines == len(BUG.splitlines())


def test_line_map_mismatch_is_rejected() -> None:
    with pytest.raises(ValueError):
        apply_hunks(BUG, parse_patch(_block(BUG_FULL_LINE, FIXED_FULL_LINE)).hunks, line_map=(1, 2))


# --------------------------------------------------------------- Verilog-95 非 ANSI 端口

#: CirFix 数据集里的真实历史 RTL：``module m(Y7, ...);`` + ``output Y7, ...;``
#: 用 buggy_var 这一份，因为它正是 deepseek 那条真实补丁的落点（含 {en,A,B,en}）
CIRFIX_DECODER = REPO_ROOT / "examples" / "cirfix_decoder_3_to_8_buggy_var"
NON_ANSI = (CIRFIX_DECODER / "rtl" / "decoder_3to8_buggy.v").read_text(encoding="utf-8")
#: deepseek-v4.1-flash 在该样本上的真实补丁（修复 {en,A,B,en} → {en,A,B,C}）
NON_ANSI_SEARCH = (
    "     assign {Y7,Y6,Y5,Y4,Y3,Y2,Y1,Y0} = ( {en,A,B,en} == 4'b1000) ? 8'b1111_1110 :"
)
NON_ANSI_REPLACE = (
    "     assign {Y7,Y6,Y5,Y4,Y3,Y2,Y1,Y0} = ( {en,A,B,C} == 4'b1000) ? 8'b1111_1110 :"
)


def test_extract_interface_supports_verilog95_non_ansi_ports() -> None:
    interface = extract_interface(NON_ANSI)
    assert interface.name == "decoder_3to8"
    # 顺序以模块头为准
    assert [port.name for port in interface.ports] == [
        "Y7", "Y6", "Y5", "Y4", "Y3", "Y2", "Y1", "Y0", "A", "B", "C", "en",
    ]
    assert all(port.direction == "output" for port in interface.ports[:8])
    assert all(port.width == "1" for port in interface.ports)
    assert interface.ports[-1] == PortSpec(name="en", direction="input", width="1")


def test_non_ansi_patch_that_fixes_logic_keeps_interface() -> None:
    """真实被误判的补丁：现在应该能应用且接口不变（曾报 INTERFACE_CHANGED detail=Y7）。"""
    before = extract_interface(NON_ANSI)
    application = apply_hunks(
        NON_ANSI, parse_patch(_block(NON_ANSI_SEARCH, NON_ANSI_REPLACE)).hunks
    )
    assert "{en,A,B,C}" in application.text
    check_interface_unchanged(before, extract_interface(application.text))


def test_non_ansi_real_patch_passes_interface_contract() -> None:
    """同一补丁走完整流水线：接口契约（来自 spec）也必须通过。"""
    spec = load_spec_yaml(CIRFIX_DECODER / "spec.yaml")
    application = apply_model_patch(
        source=NON_ANSI,
        response=_patch((NON_ANSI_SEARCH, NON_ANSI_REPLACE)),
        spec=spec,
        rtl_name="decoder_3to8_buggy.v",
    )
    assert "{en,A,B,C}" in application.text


def test_non_ansi_port_without_body_declaration_still_rejected() -> None:
    """body 里没有声明的端口仍然 fail-closed，不猜方向。"""
    with pytest.raises(PatchRejected) as excinfo:
        extract_interface("module m(a, b);\n  input a;\nendmodule\n")
    assert excinfo.value.code == "INTERFACE_CHANGED"
    assert excinfo.value.detail == "b"


# ------------------------------------------------- 非 ANSI 下的篡改仍必须 fail-closed
#
# `extract_interface` 支持 Verilog-95 写法（E1 修复假拒），但"能解析"不等于"能改"：
# 方向、位宽、模块名、声明结构任何一处变动都必须继续被拒，否则修复解析就等于
# 打开了绕过接口闸门的口子。下面每组用例锁住一个方向。

#: spec.design 与 module 名**本来就不相等**的样本（CirFix 目录名 vs SV 模块名）
MUX_DIR = REPO_ROOT / "examples" / "cirfix_mux_4_1_kgoliya_buggy1"
MUX_RTL = (MUX_DIR / "rtl" / "mux_4to1_case_buggy.v").read_text(encoding="utf-8")


def _whole_line(source: str, needle: str) -> str:
    """取包含 ``needle`` 的整行原文（补丁的 SEARCH 必须整行精确匹配）。"""
    return next(line for line in source.splitlines() if needle in line)


def test_module_rename_rejected_when_spec_design_differs() -> None:
    """``require_design_name=False`` 只跳过"与 spec.design 相等"这一项，改模块名仍被拒。"""
    spec = load_spec_yaml(MUX_DIR / "spec.yaml")
    assert spec.design != "mux_4to1_case"  # 前提：样本的 spec.design 本来就不等于模块名

    line = _whole_line(MUX_RTL, "module mux_4to1_case")
    response = _block(line, line.replace("mux_4to1_case", "mux_4to1"))
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=MUX_RTL, response=response, spec=spec, rtl_name="mux_4to1_case_buggy.v"
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"
    assert "模块名" in excinfo.value.message


def test_non_ansi_direction_change_is_rejected() -> None:
    """非 ANSI：把 ``output Y7, ...;`` 改成 ``input`` 属于改接口，必须拒。"""
    spec = load_spec_yaml(CIRFIX_DECODER / "spec.yaml")
    line = _whole_line(NON_ANSI, "output Y7")
    response = _block(line, line.replace("output", "input", 1))
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=NON_ANSI, response=response, spec=spec, rtl_name="decoder_3to8_buggy.v"
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"


def test_non_ansi_width_change_is_rejected() -> None:
    """非 ANSI：给 1 位输出加 ``[3:0]`` 属于改接口，必须拒。"""
    spec = load_spec_yaml(CIRFIX_DECODER / "spec.yaml")
    line = _whole_line(NON_ANSI, "output Y7")
    response = _block(line, line.replace("output Y7", "output [3:0] Y7"))
    with pytest.raises(PatchRejected) as excinfo:
        apply_model_patch(
            source=NON_ANSI, response=response, spec=spec, rtl_name="decoder_3to8_buggy.v"
        )
    assert excinfo.value.code == "INTERFACE_CHANGED"


def test_non_ansi_duplicate_declaration_is_rejected() -> None:
    """同一端口被声明两次（方向冲突）不猜哪个生效，直接拒。"""
    source = "module m(a, b);\n  input a;\n  input b;\nendmodule\n"
    tampered = source.replace("  input b;", "  input b;\n  output a;")
    with pytest.raises(PatchRejected) as excinfo:
        extract_interface(tampered)
    assert excinfo.value.code == "INTERFACE_CHANGED"
    assert excinfo.value.detail == "a"


def test_non_ansi_repeated_same_direction_declaration_is_rejected() -> None:
    """同名重复声明（即使方向一致）也有歧义，同样拒。"""
    with pytest.raises(PatchRejected) as excinfo:
        extract_interface("module m(a);\n  input a;\n  input a;\nendmodule\n")
    assert excinfo.value.code == "INTERFACE_CHANGED"
    assert excinfo.value.detail == "a"


def test_mixed_ansi_and_non_ansi_header_is_rejected() -> None:
    """混合风格：头部部分端口带方向、部分不带，不猜，缺方向的那项 fail-closed。"""
    with pytest.raises(PatchRejected) as excinfo:
        extract_interface("module m(input a, b);\n  input b;\nendmodule\n")
    assert excinfo.value.code == "INTERFACE_CHANGED"
    assert excinfo.value.detail == "b"
