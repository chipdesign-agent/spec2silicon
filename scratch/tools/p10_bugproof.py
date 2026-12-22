"""Phase 10 记账取证：注入 bug 批次的 batch_id / rows / FAIL 数 / failures 计数 / flaky。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in sorted(ROOT.glob("out/p10_bug_*.json")):
    report = json.loads(path.read_text(encoding="utf-8"))
    rows = report.get("rows", [])
    statuses = {r.get("status") for r in rows}
    fails = sorted({((r.get("counts") or {}).get("failures")) for r in rows})
    flaky = sorted({r.get("flaky") for r in rows})
    names = sorted({r.get("test_id", "") for r in rows})
    print(
        f"{path.name:<46} batch={report.get('batch_id')} rows={len(rows)} "
        f"blocked={report.get('blocked')} status={sorted(statuses)} failures={fails} "
        f"flaky={flaky} suite={names}"
    )
