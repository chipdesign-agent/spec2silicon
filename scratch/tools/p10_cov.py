"""Phase 10 覆盖率取证：从 run_ladder --coverage 的行里定位覆盖率 Artifact 并读原生 summary.txt。

只读，不重跑工具。
"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def dump(obj, prefix=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                print(f"{prefix}{k}:")
                dump(v, prefix + "  ")
            else:
                print(f"{prefix}{k} = {str(v)[:120]}")
    elif isinstance(obj, list):
        print(f"{prefix}[{len(obj)}]")
        for item in obj[:2]:
            dump(item, prefix + "  ")


for name in sys.argv[1:]:
    path = ROOT / "out" / name
    if not path.exists():
        print(f"===== {name}: MISSING")
        continue
    report = json.loads(path.read_text(encoding="utf-8"))
    print(f"===== {name} batch={report.get('batch_id')} blocked={report.get('blocked')}")
    for row in report.get("rows", [])[:1]:
        dump(row, "  ")
    # 覆盖率归档：按 batch_id 扫描 artifacts 下同名 run 目录
    for cand in sorted(ROOT.glob(f"artifacts/*{str(report.get('batch_id', '')).split('-')[-1][:16]}*")):
        print(f"  artifact dir: {cand.name}")
