#!/usr/bin/env bash
# Phase 9：检查第一次 probe 的真实结果，然后继续跑 --compat 与 formal fifo_all。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p9-cli2.log
PY=/home/aw/.venvs/cda/bin/python
: > "$LOG"
cd "$REPO" || exit 1
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:formal

echo "== inspect probe json ==" >> "$LOG"
"$PY" "$REPO/scratch/tools/p9_show_probe.py" >> "$LOG" 2>&1
echo "inspect_exit=$?" >> "$LOG"

echo "== probe --compat ==" >> "$LOG"
"$PY" scratch/tools/eda.py probe --compat > "$REPO/out/p9_compat_sections.txt" 2>> "$LOG"
echo "compat_exit=$?" >> "$LOG"

echo "== formal fifo_all --probe-first ==" >> "$LOG"
"$PY" scratch/tools/eda.py formal fifo_all --probe-first > "$REPO/out/p9_formal_fifo_all.json" 2>> "$LOG"
echo "formal_exit=$?" >> "$LOG"

echo "== formal summary ==" >> "$LOG"
"$PY" "$REPO/scratch/tools/p9_show_formal.py" >> "$LOG" 2>&1
echo "summary_exit=$?" >> "$LOG"

tail -70 "$LOG"
