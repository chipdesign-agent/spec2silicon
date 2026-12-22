#!/usr/bin/env bash
# 写入 PROGRESS.md 之前，先逐条复核 p11_progress_append.md 里的关键数字来源。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== /home/aw/cda-p11-*.log 清单 ==="
ls -l --time-style=full-iso /home/aw/cda-p11-*.log 2>/dev/null
echo "=== 门禁日志尾部（pytest / ruff） ==="
for f in /home/aw/cda-p11-gates.log /home/aw/cda-p11-pytest.log /home/aw/cda-p11-ruff.log; do
    [ -f "$f" ] && { echo "--- $f"; tail -6 "$f"; }
done
echo "=== baseline 表与指针 ==="
python3 - <<'PYEOF'
import json
import sqlite3
from pathlib import Path

con = sqlite3.connect("runs/regression.db")
print("baseline rows:", con.execute("SELECT COUNT(*) FROM baseline").fetchone()[0])
for version, ts, size in con.execute(
    "SELECT version, created_at, LENGTH(payload) FROM baseline ORDER BY version"
):
    print(f"  v{version} ts={ts} payload_bytes={size}")
ptr = Path("runs/baseline.json")
print("baseline.json exists:", ptr.exists())
if ptr.exists():
    data = json.loads(ptr.read_text(encoding="utf-8"))
    print("  batch_id:", data.get("batch_id"), "cases:", len(data.get("cases", [])))
print("run rows:", con.execute("SELECT COUNT(*) FROM run").fetchone()[0])
print("batch rows:", con.execute("SELECT COUNT(*) FROM batch").fetchone()[0])
for design, cnt in con.execute(
    "SELECT design, COUNT(*) FROM run GROUP BY design ORDER BY design"
):
    print(f"  run/{design}: {cnt}")
PYEOF
echo "=== 四个批次的行/status ==="
python3 - <<'PYEOF'
import sqlite3

con = sqlite3.connect("runs/regression.db")
batches = [
    "run-20261213T105349Z-b968b5adc68c46a3b1d3ef0c668b7648",
    "run-20261213T105712Z-9fc428d311654f8b913be19fde0bb1b0",
    "run-20261213T110214Z-8e54e7bc4b144089871b3c1bf0f7c33d",
    "run-20261213T110450Z-8d5fbf51a9cb4c5282b86a9e0cd17b7e",
    "run-20261213T111728Z-6dfcc6c38f564fe8afcd3554b768de91",
]
for batch in batches:
    rows = con.execute(
        "SELECT test_id, status FROM run WHERE batch_id=? ORDER BY test_id, id", (batch,)
    ).fetchall()
    print(batch, "rows=", len(rows), rows[:12])
PYEOF
