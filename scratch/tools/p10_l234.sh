#!/usr/bin/env bash
# Phase 10 L2-L4 逐级真实回归（不带 --coverage，避开已登记的 5.050 行报告混 BRDA 问题）。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p10-l234.log
: > "$LOG"
for des in apb uart spi axi_lite; do
  bash "$REPO/scratch/tools/p10_run.sh" "$des" plain >> "$LOG" 2>&1
  echo "##### $des done" >> "$LOG"
done
grep -E '^##|blocked|PASS|FAIL|L[0-9]|ladder_exit|batch_id' "$LOG" | tail -60
