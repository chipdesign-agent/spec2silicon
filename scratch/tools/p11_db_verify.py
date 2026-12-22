"""Phase 11 记账前复核：只读 regression.db，核对 append 里的关键数字。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

DB = Path("runs/regression.db")
BATCHES = [
    "run-20261213T105349Z-b968b5adc68c46a3b1d3ef0c668b7648",  # A golden
    "run-20261213T105712Z-9fc428d311654f8b913be19fde0bb1b0",  # B bug
    "run-20261213T110214Z-8e54e7bc4b144089871b3c1bf0f7c33d",  # C bug rerun
    "run-20261213T110450Z-8d5fbf51a9cb4c5282b86a9e0cd17b7e",  # D fixed
    "run-20261213T111728Z-6dfcc6c38f564fe8afcd3554b768de91",  # E flaky
]


def main() -> None:
    con = sqlite3.connect(DB)
    print("== tables ==")
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    print(tables)
    for table in ("run", "batch", "baseline"):
        if table not in tables:
            continue
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]  # noqa: S608
        print(f"{table} columns: {cols}")

    print("== baseline ==")
    for row in con.execute("SELECT * FROM baseline ORDER BY rowid"):
        keys = [c for c in con.execute("SELECT * FROM baseline LIMIT 0").description]
        names = [k[0] for k in keys]
        summary = {
            name: (len(str(value)) if name == "payload" else value)
            for name, value in zip(names, row, strict=True)
        }
        print(" ", summary)

    ptr = Path("runs/baseline.json")
    print("baseline.json exists:", ptr.exists())
    if ptr.exists():
        data = json.loads(ptr.read_text(encoding="utf-8"))
        print("  keys:", sorted(data))
        for field in ("batch_id", "created_at", "design"):
            if field in data:
                print(f"  {field}: {data[field]}")
        print("  cases:", len(data.get("cases", data.get("tests", []))))

    print("== per-batch rows ==")
    for batch in BATCHES:
        rows = con.execute(
            "SELECT test_id, status, checksum_rtl FROM run WHERE batch_id=? ORDER BY test_id",
            (batch,),
        ).fetchall()
        print(f"  {batch}: rows={len(rows)}")
        for test_id, status, checksum in rows:
            print(f"    {test_id:<28} {status:<5} rtl={checksum[:20] if checksum else None}")

    print("== totals ==")
    print("  run rows:", con.execute("SELECT COUNT(*) FROM run").fetchone()[0])
    if "batch" in tables:
        print("  batch rows:", con.execute("SELECT COUNT(*) FROM batch").fetchone()[0])
    print("  cycle_trace refs:", con.execute(
        "SELECT COUNT(*) FROM run WHERE artifacts LIKE '%cycle_trace%'"
    ).fetchone()[0])
    print("  failure_window refs:", con.execute(
        "SELECT COUNT(*) FROM run WHERE artifacts LIKE '%failure_window%'"
    ).fetchone()[0])


if __name__ == "__main__":
    main()
