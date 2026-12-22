"""Phase 10 记账取证：把 run_ladder --json 的汇总摊平成可直接引用的行。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
name = sys.argv[1] if len(sys.argv) > 1 else "p10_l1_async_fifo.json"
report = json.loads((ROOT / "out" / name).read_text(encoding="utf-8"))
print(f"batch_id={report.get('batch_id')} blocked={report.get('blocked')} rows={len(report.get('rows', []))}")
print(f"{'L':<3} {'design/test':<22} {'seed/rep':<12} {'status':<8} {'flaky':<6} counts")
for row in report.get("rows", []):
    counts = row.get("counts") or {}
    cov = row.get("coverage") or {}
    print(
        f"{row['level']:<3} {row['design'] + '/' + row['test_id']:<22} "
        f"{str(row['seed']) + '/' + str(row['repetition']):<12} "
        f"{row['status']:<8} {str(row['flaky']):<6} "
        f"tests={counts.get('tests')} failures={counts.get('failures')} errors={counts.get('errors')} "
        f"cov={cov or '-'}"
    )
iso = report.get("isolation") or {}
print(f"isolation: requested={iso.get('requested')} effective={iso.get('effective')} image={iso.get('image')}")
