"""Phase 10 记账取证：把每个覆盖率批次的 run 目录、工具原生 summary.txt 归档路径列出来。"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in sorted(ROOT.glob("out/p10_cov_*_visible.json")) + sorted(
    ROOT.glob("out/p10_cov_*_hidden.json")
):
    raw = path.read_text(encoding="utf-8").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        print(f"{path.name}: NOT JSON -> {raw[:120]}")
        continue
    if isinstance(data, list):
        data = data[0] if data else {}
    run = re.search(r"run-\d{8}T\d{6}Z-[0-9a-f]{32}", json.dumps(data))
    print(f"== {path.name}")
    print(f"   keys={sorted(data)[:8]}")
    print(f"   run={run.group(0) if run else '?'}")
    if run:
        d = ROOT / "scratch" / run.group(0)
        if d.exists():
            for sub in sorted(d.rglob("summary.txt")):
                print(f"   {sub.relative_to(ROOT)}")
                for line in sub.read_text(encoding="utf-8", errors="replace").splitlines():
                    print(f"      {line}")
            for sub in sorted(d.rglob("export-summary.json")):
                print(f"   {sub.relative_to(ROOT)}: {sub.read_text(encoding='utf-8', errors='replace')[:300]}")
        else:
            print(f"   MISSING {d}")
