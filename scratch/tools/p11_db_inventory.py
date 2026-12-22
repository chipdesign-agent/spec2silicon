"""Phase 11 盘点：runs/regression.db 的批次 / 行数 / 基线状态，以及 runs/ 目录实况。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
db = ROOT / "runs" / "regression.db"
print(f"db={db} exists={db.is_file()} size={db.stat().st_size if db.is_file() else 0}")
print("runs/ 目录：", sorted(p.name for p in (ROOT / "runs").iterdir()))
con = sqlite3.connect(db)
try:
    for table in ("batch", "run", "baseline"):
        n = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"table {table}: rows={n}")
    print("--- 最近 8 个批次 ---")
    for row in con.execute(
        "SELECT batch_id, repeats, completed, ts FROM batch ORDER BY ts DESC LIMIT 8"
    ):
        runs = con.execute(
            "SELECT COUNT(*), SUM(status='PASS'), SUM(status<>'PASS') "
            "FROM run WHERE batch_id=?",
            (row[0],),
        ).fetchone()
        designs = [
            d[0] for d in con.execute(
                "SELECT DISTINCT design FROM run WHERE batch_id=? ORDER BY 1", (row[0],)
            )
        ]
        print(f"  {row[0]} ts={row[3]} repeats={row[1]} completed={row[2]} "
              f"runs={runs[0]} pass={runs[1]} nonpass={runs[2]} designs={designs}")
    print("--- 基线版本 ---")
    for version, batch_id, ts in con.execute(
        "SELECT version, batch_id, ts FROM baseline ORDER BY version"
    ):
        print(f"  v{version} batch={batch_id} ts={ts}")
    latest = con.execute(
        "SELECT payload FROM baseline ORDER BY version DESC LIMIT 1"
    ).fetchone()
    if latest:
        import json

        payload = json.loads(latest[0])
        cases = payload.get("cases", {})
        print(f"  latest baseline cases={len(cases)}")
        for key, entry in list(cases.items())[:12]:
            print(f"    {key} status={entry.get('status')} flaky={entry.get('flaky')} "
                  f"runs={len(entry.get('runs', []))} "
                  f"checksum_test={str(entry.get('checksum_test'))[:12]} "
                  f"checksum_rtl={str(entry.get('checksum_rtl'))[:12]}")
finally:
    con.close()
