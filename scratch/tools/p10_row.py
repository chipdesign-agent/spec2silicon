"""Phase 10 取证：打印覆盖率行的原始字段，确认分母不是空报告。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
name = sys.argv[1]
report = json.loads((ROOT / "out" / name).read_text(encoding="utf-8"))
row = report["rows"][0]
print(json.dumps(row, ensure_ascii=False, indent=2)[:2000])
refs = row.get("artifacts") or row.get("refs") or {}
print("artifact keys:", sorted(refs))
