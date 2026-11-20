"""阈值拒单的离线分类（数学下界），供 E1 汇总与报告使用。

背景：``apply_hunks`` 的改动占比按 **search + replace 双向计行**，
``changed = Σ(len(search) + len(replace))``。要改 k 行，等长片段里至少交 2k 行，因此

    ratio_min(k) = 2k / 文件行数

当 ``2k / L > 阈值`` 时，**任何**等价补丁都会被拒——与模型写得好不好无关。
这一分类只做数学判断，不重放、不调用模型、不改变任何判据：

* ``impossible`` —— 下界已超阈值：该补丁因阈值被拒是结构性结果；
* ``floor_ok``   —— 下界仍可行：存在更小的等效补丁（是否找到是另一个问题）；
* ``unknown``    —— 拿不到原始响应或改动行数（旧结果/录制缺失），不猜。

注意：这里算的是**下界**，不是"最小等效补丁"。不要把 ``floor_ok`` 读成"本可以过"。
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

THRESHOLD_CODE = "EDIT_RATIO_EXCEEDED"

IMPOSSIBLE = "impossible"
FLOOR_OK = "floor_ok"
UNKNOWN = "unknown"


def floor_changed(hunks: Iterable[tuple[str, str]]) -> int:
    """双向计费下的最小改动行数下界：逐块比较 search/replace，累计两侧不等行数。"""
    total = 0
    for search, replace in hunks:
        matcher = difflib.SequenceMatcher(
            None, search.splitlines(), replace.splitlines(), autojunk=False
        )
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            total += (i2 - i1) + (j2 - j1)
    return total


def classify(*, floor: int | None, total: int | None, threshold: float) -> str:
    """按数学下界分类；缺数据返回 ``unknown``（不猜）。"""
    if floor is None or not total or total <= 0:
        return UNKNOWN
    return IMPOSSIBLE if floor / total > threshold else FLOOR_OK


@dataclass(frozen=True)
class PatchThresholdAudit:
    """单条阈值拒单补丁的分类证据。"""

    code: str
    changed: int | None
    total: int | None
    floor: int | None
    ratio: float | None
    floor_ratio: float | None
    math: str
    response_chars: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "changed": self.changed,
            "total": self.total,
            "floor": self.floor,
            "ratio": self.ratio,
            "floor_ratio": self.floor_ratio,
            "math": self.math,
            "response_chars": self.response_chars,
        }


def audit_response(
    response: str | None,
    *,
    total_lines: int | None,
    threshold: float,
    code: str = THRESHOLD_CODE,
    response_chars: int | None = None,
) -> PatchThresholdAudit:
    """从原始响应重建一次阈值判定（只读解析，不应用补丁）。"""
    if not response or not total_lines or total_lines <= 0:
        return PatchThresholdAudit(
            code=code,
            changed=None,
            total=total_lines,
            floor=None,
            ratio=None,
            floor_ratio=None,
            math=UNKNOWN,
            response_chars=response_chars,
        )
    from app.agent.patches import PatchRejected, parse_patch

    try:
        parsed = parse_patch(response)
    except PatchRejected:
        # 能走到阈值说明当时解析是成功的；这里解析失败只可能是响应被改动，按未知处理
        return PatchThresholdAudit(
            code=code,
            changed=None,
            total=total_lines,
            floor=None,
            ratio=None,
            floor_ratio=None,
            math=UNKNOWN,
            response_chars=response_chars,
        )
    hunks = tuple((hunk.search, hunk.replace) for hunk in parsed.hunks)
    changed = sum(len(h.search.splitlines()) + len(h.replace.splitlines()) for h in parsed.hunks)
    floor = floor_changed(hunks)
    return PatchThresholdAudit(
        code=code,
        changed=changed,
        total=total_lines,
        floor=floor,
        ratio=round(changed / total_lines, 4),
        floor_ratio=round(floor / total_lines, 4),
        math=classify(floor=floor, total=total_lines, threshold=threshold),
        response_chars=response_chars,
    )


def summarize_audits(audits: Sequence[PatchThresholdAudit]) -> dict[str, int]:
    """按分类计数；未知单列，不计入 either 侧。"""
    return {
        "patches": len(audits),
        "impossible_patches": sum(1 for item in audits if item.math == IMPOSSIBLE),
        "floor_ok_patches": sum(1 for item in audits if item.math == FLOOR_OK),
        "unknown_patches": sum(1 for item in audits if item.math == UNKNOWN),
    }
