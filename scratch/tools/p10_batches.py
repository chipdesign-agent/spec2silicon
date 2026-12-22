"""Phase 10 记账取证：逐级 plain 批次与单批次全阶梯的 batch_id / 行数 / 结果。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
names = [
    "p10_l1_async_fifo.json", "p10_async_fifo_plain.json", "p10_apb_plain.json",
    "p10_uart_plain.json", "p10_spi_plain.json", "p10_axi_lite_plain.json",
    "p10_full_ladder.json", "p10_restore_ladder.json", "p10_spi_recheck.json",
    "p10_async_fifo_cov.json",
]
for name in names:
    path = ROOT / "out" / name
    if not path.exists():
        print(f"{name:<28} MISSING")
        continue
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"{name:<28} NOT JSON ({exc.msg})")
        continue
    rows = report.get("rows", [])
    passed = sum(1 for r in rows if r.get("status") == "PASS")
    tests = sorted({f"{r['design']}/{r['test_id']}={((r.get('counts') or {}).get('tests'))}" for r in rows})
    print(
        f"{name:<28} batch={report.get('batch_id')} blocked={report.get('blocked')} "
        f"rows={len(rows)} PASS={passed} tests登记={tests}"
    )
