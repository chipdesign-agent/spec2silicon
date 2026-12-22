#!/usr/bin/env bash
# Phase 9 收尾取证：复跑 fifo_all（带 cover_hits 的新逻辑）+ 正式入口登记 COMPAT。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p9-final.log
PY=/home/aw/.venvs/cda/bin/python
: > "$LOG"
cd "$REPO" || exit 1
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:formal

echo "== formal fifo_all --probe-first (rerun) ==" >> "$LOG"
"$PY" "$REPO/scratch/tools/eda.py" formal fifo_all --probe-first \
  > "$REPO/out/p9_formal_fifo_all.json" 2>> "$LOG"
echo "formal_exit=$?" >> "$LOG"
"$PY" "$REPO/scratch/tools/p9_show_formal.py" >> "$LOG" 2>&1
echo "summary_exit=$?" >> "$LOG"

echo "== register compat via formal_environment ==" >> "$LOG"
"$PY" "$REPO/scratch/tools/p9_register_compat.py" > "$REPO/out/p9_compat_register.json" 2>> "$LOG"
echo "register_exit=$?" >> "$LOG"
cat "$REPO/out/p9_compat_register.json" >> "$LOG" 2>&1

tail -70 "$LOG"
