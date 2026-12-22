"""Phase 9：打印真实 probe 报告的逐项状态（不推断，只回显工具输出）。"""
from __future__ import annotations

import json
from pathlib import Path

path = Path(__file__).resolve().parents[2] / "out" / "p9_probe_environment.json"
report = json.loads(path.read_text(encoding="utf-8"))
print("captured_at", report["captured_at"], "isolation", report["isolation"],
      "image", report["image"], "formal", report["formal_status"],
      "backend", report["backend_status"], "solver", report["solver"])
for name, item in report["items"].items():
    raw = (item["raw_output"] or "").strip().replace("\n", " / ")
    print(f"{name:14s} {item['status']:13s} {raw[:90]}")
    if item["reason"]:
        print(f"{'':14s} reason: {item['reason']}")
