"""用真实 Yosys 0.68 stat.rpt 与历史两种格式校验 parse_stat 合同。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
sys.path.insert(0, str(ROOT))

from app.tools.eda.yosys import parse_stat, verify_synthesis_outputs  # noqa: E402

RUN = "run-20261213T124412Z-bb23406767d2415693f2cf7be1c31d1f"
REAL = (ROOT / "artifacts" / RUN / "stat_rpt/v0001/stat.rpt").read_text("utf-8")
NETLIST = (ROOT / "artifacts" / RUN / "netlist_json/v0001/netlist.json").read_bytes()

# 真实交叉校验：stat 与 write_json 必须逐类型一致
cross = verify_synthesis_outputs(REAL, NETLIST, top="fifo")
print(f"cross-check OK: cells={cross['cells']} area={cross['area']} types={len(cross['cell_types'])}")

LEGACY = "=== fifo ===\n   Number of cells: 2\n     \\DFF 1\n     $mux 1\n"
MID = "=== fifo ===\n        2 cells\n        1 DFF\n        1 $mux\n"

for label, text in (("legacy", LEGACY), ("mid", MID), ("real-0.68", REAL)):
    out = parse_stat(text, top="fifo")
    print(f"--- {label}: cells={out['cells']} area={out['area']} types={len(out['cell_types'])}")
    if label == "real-0.68":
        print(json.dumps(out["cell_types"], indent=1))
        print("evidence keys:", sorted(out["evidence"])[:6], "...", len(out["evidence"]))

# 负例：明细被截断（总数与分类不一致）必须仍然拒绝
truncated = REAL.replace("      149  7.3E+03   sg13g2_dfrbpq_1\n", "")
try:
    parse_stat(truncated, top="fifo")
except Exception as exc:  # noqa: BLE001
    print("负例1 OK ->", exc)
else:
    print("负例1 FAILED：截断明细未被拒绝")

# 负例：两个 top 段
two = REAL + "\n=== other ===\n      1  1.0   x\n      1  1.0 cells\n"
try:
    parse_stat(two, top="fifo")
except Exception as exc:  # noqa: BLE001
    print("负例2 OK ->", exc)
else:
    print("负例2 FAILED：多段 stat 未被拒绝")

# 负例：有面积列但没有 Chip area 行
noarea = "=== fifo ===\n      2  10.0 cells\n      1  5.0   a\n      1  5.0   b\n"
try:
    parse_stat(noarea, top="fifo")
except Exception as exc:  # noqa: BLE001
    print("负例3 OK ->", exc)
else:
    print("负例3 FAILED：缺面积行未被拒绝")
