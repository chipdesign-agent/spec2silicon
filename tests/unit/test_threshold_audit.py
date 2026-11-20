"""阈值拒单的离线数学分类单测（``bench/e1/threshold_audit.py``）。

只验证判定逻辑本身：不重放、不调模型、不写任何文件。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agent.patches import PatchRejected, parse_patch
from bench.e1.runner import audit_threshold_patches, response_index
from bench.e1.threshold_audit import (
    FLOOR_OK,
    IMPOSSIBLE,
    THRESHOLD_CODE,
    UNKNOWN,
    PatchThresholdAudit,
    audit_response,
    classify,
    floor_changed,
    summarize_audits,
)


def _patch(*hunks: tuple[list[str], list[str]]) -> str:
    blocks: list[str] = []
    for search, replace in hunks:
        blocks.append("<<<<<<< SEARCH")
        blocks.extend(search)
        blocks.append("=======")
        blocks.extend(replace)
        blocks.append(">>>>>>> REPLACE")
    return "\n".join(blocks) + "\n"


# ------------------------------------------------------------------ floor_changed


def test_floor_counts_both_sides_of_a_one_line_change() -> None:
    search = ["    if (a) y = 0;"]
    replace = ["    if (a) y = 1;"]
    assert floor_changed([("\n".join(search), "\n".join(replace))]) == 2


def test_floor_is_zero_when_replace_equals_search() -> None:
    text = "    assign y = a & b;"
    assert floor_changed([(text, text)]) == 0


def test_floor_counts_pure_insertion_once() -> None:
    search = "    assign y = a;"
    replace = "    assign y = a;\n    assign z = b;"
    # 纯插入一行：search 侧 0 行、replace 侧 1 行
    assert floor_changed([(search, replace)]) == 1


def test_floor_sums_across_hunks() -> None:
    hunks = [
        ("alpha", "beta"),            # 2
        ("    x = 1;", "    x = 2;"),  # 2
        ("same", "same"),             # 0
    ]
    assert floor_changed(hunks) == 4


# ---------------------------------------------------------------------- classify


def test_classify_boundary_equal_to_threshold_is_feasible() -> None:
    """``apply_hunks`` 用 ``ratio > max`` 拒单，正好等于阈值时不会被拒。"""
    assert classify(floor=3, total=10, threshold=0.30) == FLOOR_OK


def test_classify_above_threshold_is_impossible() -> None:
    assert classify(floor=4, total=10, threshold=0.30) == IMPOSSIBLE


def test_classify_missing_data_is_unknown() -> None:
    assert classify(floor=None, total=10, threshold=0.30) == UNKNOWN
    assert classify(floor=2, total=0, threshold=0.30) == UNKNOWN


# ----------------------------------------------------------------- audit_response


def test_audit_response_reconstructs_ratio_and_floor() -> None:
    response = _patch((["    if (a) y = 0;"], ["    if (a) y = 1;"]))
    audit = audit_response(response, total_lines=10, threshold=0.30)
    assert audit.code == THRESHOLD_CODE
    assert audit.changed == 2
    assert audit.total == 10
    assert audit.floor == 2
    assert audit.ratio == pytest.approx(0.2)
    assert audit.floor_ratio == pytest.approx(0.2)
    assert audit.math == FLOOR_OK


def test_audit_response_small_file_is_math_impossible() -> None:
    response = _patch((["    if (a) y = 0;"], ["    if (a) y = 1;"]))
    audit = audit_response(response, total_lines=6, threshold=0.30)
    # changed = 2/6 = 0.3333 被拒；下界同样是 2 行 → 任何等价补丁都会被拒
    assert audit.ratio == pytest.approx(0.3333)
    assert audit.floor_ratio == pytest.approx(0.3333)
    assert audit.math == IMPOSSIBLE


def test_audit_response_missing_response_is_unknown() -> None:
    audit = audit_response(None, total_lines=10, threshold=0.30, response_chars=123)
    assert audit.math == UNKNOWN
    assert audit.changed is None
    assert audit.response_chars == 123


def test_audit_response_unparsable_text_is_unknown_not_impossible() -> None:
    audit = audit_response("这里没有补丁块", total_lines=10, threshold=0.30)
    assert audit.math == UNKNOWN


def test_audit_response_zero_total_is_unknown() -> None:
    response = _patch((["a"], ["b"]))
    assert audit_response(response, total_lines=0, threshold=0.30).math == UNKNOWN


def test_parse_patch_agrees_with_audit_changed_count() -> None:
    """changed 的算法必须与 ``apply_hunks`` 同源，否则分类会系统性偏移。"""
    response = _patch(
        (["line1", "line2"], ["line1", "lineX"]),
        (["tail"], ["tail", "extra"]),
    )
    parsed = parse_patch(response)
    expected = sum(len(h.search.splitlines()) + len(h.replace.splitlines()) for h in parsed.hunks)
    assert audit_response(response, total_lines=20, threshold=0.30).changed == expected


# ---------------------------------------------------------------- summarize_audits


def test_summarize_audits_counts_each_bucket() -> None:
    audits = [
        PatchThresholdAudit("EDIT_RATIO_EXCEEDED", 2, 6, 2, 0.3333, 0.3333, IMPOSSIBLE),
        PatchThresholdAudit("EDIT_RATIO_EXCEEDED", 2, 10, 2, 0.2, 0.2, FLOOR_OK),
        PatchThresholdAudit("EDIT_RATIO_EXCEEDED", None, 10, None, None, None, UNKNOWN),
    ]
    counts = summarize_audits(audits)
    assert counts == {
        "patches": 3,
        "impossible_patches": 1,
        "floor_ok_patches": 1,
        "unknown_patches": 1,
    }


# ------------------------------------------------------- runner 侧：录制回查与日志过滤


def _write_record(directory: Path, response: str, name: str = "r1.json") -> str:
    import hashlib

    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(json.dumps({"response": response}), encoding="utf-8")
    return hashlib.sha256(response.encode("utf-8")).hexdigest()


def test_response_index_maps_sha_to_response(tmp_path: Path) -> None:
    response = _patch((["a"], ["b"]))
    sha = _write_record(tmp_path, response)
    index = response_index(tmp_path)
    assert index[sha] == response


def test_audit_threshold_patches_skips_non_threshold_rejections(tmp_path: Path) -> None:
    response = _patch((["a"], ["b"]))
    sha = _write_record(tmp_path, response)
    logs = [
        {
            "decision": "rejected",
            "rejection": {"code": "NO_PATCH"},
            "response_sha256": sha,
            "debug_round": 1,
        },
        {
            "decision": "rejected",
            "rejection": {"code": THRESHOLD_CODE},
            "response_sha256": sha,
            "response_chars": len(response),
            "debug_round": 2,
        },
        {"decision": "accepted", "patch": {}, "debug_round": 2},
    ]
    audited = audit_threshold_patches(
        logs, record_dir=tmp_path, total_lines=6, threshold=0.30
    )
    assert len(audited) == 1
    assert audited[0]["code"] == THRESHOLD_CODE
    assert audited[0]["debug_round"] == 2
    assert audited[0]["math"] == IMPOSSIBLE
    assert audited[0]["response_chars"] == len(response)


def test_audit_threshold_patches_missing_record_is_unknown(tmp_path: Path) -> None:
    logs = [
        {
            "decision": "rejected",
            "rejection": {"code": THRESHOLD_CODE},
            "response_sha256": "0" * 64,
            "debug_round": 1,
        }
    ]
    audited = audit_threshold_patches(
        logs, record_dir=tmp_path, total_lines=10, threshold=0.30
    )
    assert audited[0]["math"] == UNKNOWN
    assert audited[0]["changed"] is None


def test_parse_patch_rejects_empty_response() -> None:
    """守住语义：无效响应不会走到阈值闸门（因此 audit 里解析失败只可能是录制被改）。"""
    with pytest.raises(PatchRejected):
        parse_patch("")
