"""Phase 11 取证：打印基线表当前版本与 runs/baseline.json 指向的批次（只读）。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
con = sqlite3.connect(ROOT / "runs" / "regression.db")
rows = con.execute("SELECT version,batch_id,ts FROM baseline ORDER BY version").fetchall()
print(f"baseline_versions={len(rows)}")
for version, batch_id, ts in rows:
    print(f"  v{version} batch={batch_id} ts={ts}")
disk = ROOT / "runs" / "baseline.json"
if disk.exists():
    obj = json.loads(disk.read_text(encoding="utf-8"))
    print(f"baseline.json batch_id={obj.get('batch_id')} cases={len(obj.get('cases', {}))}")
else:
    print("baseline.json MISSING")
