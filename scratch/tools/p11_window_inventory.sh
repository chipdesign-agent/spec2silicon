#!/usr/bin/env bash
# 盘点：哪些真实 run 带 failure_window / cycle_trace；窗口里是否含内部信号。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
cd "$REPO" || exit 1
"$PY" - <<'PYEOF'
import json
import sqlite3
from collections import Counter
from pathlib import Path

import sys

ROOT = Path(".")
sys.path.insert(0, str(ROOT.resolve()))
from app.models.artifacts import ArtifactRef
from app.storage.artifact_store import ArtifactStore

store = ArtifactStore(ROOT / "artifacts")
con = sqlite3.connect(ROOT / "runs" / "regression.db")
windows = Counter()
traces = Counter()
internal = Counter()
examples: dict[str, str] = {}
for design, test_id, raw in con.execute("SELECT design,test_id,artifacts FROM run"):
    refs = json.loads(raw)
    if "failure_window" in refs:
        windows[(design, test_id)] += 1
        examples.setdefault(f"{design}/{test_id}", json.dumps(sorted(refs)))
    if "cycle_trace" in refs:
        traces[(design, test_id)] += 1
print(f"带 failure_window 的真实 run（按 design/test_id）：{dict(windows) or '无'}")
print(f"带 cycle_trace 的真实 run：{dict(traces) or '无'}")
# 抽查一份窗口，看是否含 plan 里列出的内部信号
for (design, test_id), count in windows.items():
    rows = con.execute(
        "SELECT artifacts FROM run WHERE design=? AND test_id=? ORDER BY rowid DESC",
        (design, test_id)).fetchall()
    ref = None
    for (raw_rows,) in rows:
        parsed = json.loads(raw_rows)
        if "failure_window" in parsed:
            ref = ArtifactRef.model_validate(parsed["failure_window"])
            break
    if ref is None:
        continue
    payload = json.loads(store.read_bytes(ref))
    names = sorted({name for sample in payload["samples"] for name in sample["signals"]})
    has_internal = [n for n in ("count", "wr_ptr", "rd_ptr") if n in names]
    internal[(design, test_id)] = f"{names} 内部信号={has_internal or '无'}"
    print(f"  {design}/{test_id}: signals={names} 含内部信号={has_internal or '无'}")
print(f"ref_keys 示例={examples}")
PYEOF
echo "=== artifacts 里失败现场 JSON 是否含 wr_ptr ==="
grep -rl 'wr_ptr' artifacts/ 2>/dev/null | grep -iE 'signal_window|failure|window' | head -3
echo "命中数=$(grep -rl 'wr_ptr' artifacts/ 2>/dev/null | grep -icE 'signal_window|failure|window')"
