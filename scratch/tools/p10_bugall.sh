#!/usr/bin/env bash
# Phase 10 §10.4-2 批量注入：逐个 bug 走真实回归，输出汇总到一份日志。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p10-bug-batch.log
: > "$LOG"
for pair in "$@"; do
  des=${pair%%:*}
  bug=${pair##*:}
  echo "########## $des / $bug ##########" >> "$LOG"
  bash "$REPO/scratch/tools/p10_bug.sh" "$des" "$bug" >> "$LOG" 2>&1
done
tail -90 "$LOG"
