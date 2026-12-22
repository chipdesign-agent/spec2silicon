#!/usr/bin/env bash
# 查看步骤 E 批次进度（只读）。
LOG=/home/aw/cda-p11-stepE.log
PY=/home/aw/.venvs/cda/bin/python
DB=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/runs/regression.db
echo "=== log tail ==="
tail -n 6 "$LOG" 2>/dev/null
echo "=== latest batches ==="
"$PY" - "$DB" <<'PYEOF'
import sqlite3
import sys

con = sqlite3.connect(sys.argv[1])
for batch_id, repeats, completed, ts in con.execute(
        "SELECT batch_id,repeats,completed,ts FROM batch ORDER BY ts DESC LIMIT 3"):
    rows = con.execute(
        "SELECT count(*), sum(status='PASS'), sum(status='FAIL') FROM run WHERE batch_id=?",
        (batch_id,)).fetchone()
    print(f"{ts} {batch_id} repeats={repeats} completed={completed} rows={rows}")
PYEOF
