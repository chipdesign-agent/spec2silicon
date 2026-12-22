#!/usr/bin/env bash
# Phase 9：走仓库正式 CLI（docker 隔离 + cda-eda:formal）真实跑 probe 与 formal fifo_all。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p9-cli.log
OUT=$REPO/out
PY=/home/aw/.venvs/cda/bin/python
mkdir -p "$OUT"
: > "$LOG"
cd "$REPO" || exit 1
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:formal
echo "image=$EDA_DOCKER_IMAGE isolation=$EDA_ISOLATION python=$PY" >> "$LOG"

echo "== probe (json) ==" >> "$LOG"
"$PY" scratch/tools/eda.py probe > "$OUT/p9_probe_environment.json" 2>> "$LOG"
echo "probe_exit=$?" >> "$LOG"

echo "== probe --compat ==" >> "$LOG"
"$PY" scratch/tools/eda.py probe --compat > "$OUT/p9_compat_sections.txt" 2>> "$LOG"
echo "compat_exit=$?" >> "$LOG"

echo "== formal fifo_all --probe-first ==" >> "$LOG"
"$PY" scratch/tools/eda.py formal fifo_all --probe-first > "$OUT/p9_formal_fifo_all.json" 2>> "$LOG"
echo "formal_exit=$?" >> "$LOG"

echo "== formal summary ==" >> "$LOG"
"$PY" - <<'PYEOF' >> "$LOG" 2>&1
import json, pathlib
data = json.loads(pathlib.Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/out/p9_formal_fifo_all.json").read_text("utf-8"))
for r in data:
    print(r["tasks"], r["mode"], "depth", r["depth"], "tool", r["tool_status"],
          "status", r["status"], "assert", r["assertion_count"], "cover", r["cover_count"],
          "covers_hit", r.get("cover_hits"), "traces", len(r["trace_artifacts"]),
          "archive", r["archive_files"], r["archive_bytes"], r["archive_complete"],
          "isolation", r["isolation"], r["workspace"])
    print("  reason:", r["reason"])
PYEOF
tail -80 "$LOG"
