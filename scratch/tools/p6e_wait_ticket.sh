#!/usr/bin/env bash
# 等到下一轮一次性票据出现，只打印最新一张（供浏览器走查用；不落任何文件）。
set -uo pipefail
LOG=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/p6e-stack.log
THRESHOLD=${1:-4}
for _ in $(seq 1 60); do
  n=$(grep -c 'ONE-TIME SCRATCH' "$LOG")
  if [ "$n" -ge "$THRESHOLD" ]; then break; fi
  sleep 10
done
echo "票据行数 = $(grep -c 'ONE-TIME SCRATCH' "$LOG")"
grep 'ONE-TIME SCRATCH' "$LOG" | tail -2
