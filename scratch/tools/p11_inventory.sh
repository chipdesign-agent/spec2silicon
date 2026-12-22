#!/usr/bin/env bash
# 三项只读盘点：1) 步骤 B 用的是哪个缺陷样本；2) 哪些真实批次带 cycle_trace；3) 步骤 E 进度。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
echo "=== bug 样本 sha256 ==="
sha256sum "$REPO"/examples/async_fifo/bugs/*.sv "$REPO"/examples/async_fifo/rtl/async_fifo.sv
echo "=== 带 cycle_trace 的真实 run（按批次聚合）==="
"$PY" - "$REPO" <<'PYEOF'
import json
import sqlite3
import sys
from pathlib import Path

repo = Path(sys.argv[1])
con = sqlite3.connect(repo / "runs" / "regression.db")
agg: dict[str, list[int]] = {}
for batch_id, raw in con.execute("SELECT batch_id,artifacts FROM run"):
    keys = json.loads(raw)
    if "cycle_trace" in keys:
        agg.setdefault(batch_id, [0, 0])
        agg[batch_id][0] += 1
for batch_id, (n, _) in sorted(agg.items()):
    ts = con.execute("SELECT ts FROM batch WHERE batch_id=?", (batch_id,)).fetchone()
    design = con.execute("SELECT design FROM run WHERE batch_id=? LIMIT 1", (batch_id,)).fetchone()
    print(f"  {batch_id} runs_with_cycle_trace={n} design={design[0]} ts={ts[0] if ts else '?'}")
print(f"total_batches_with_cycle_trace={len(agg)}")
PYEOF
echo "=== 步骤 E nohup 头部（是否有启动错误）==="
head -20 /home/aw/cda-p11-stepE.nohup 2>/dev/null
ls -l /home/aw/cda-p11-stepE.log 2>/dev/null
echo "=== 正在运行的容器 ==="
docker ps --format '{{.Names}} {{.Image}} {{.Status}}' | head
