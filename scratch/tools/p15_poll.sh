#!/usr/bin/env bash
# 轮询 P15 隔离栈：种子进度、票据是否签发、EDA 受管容器是否真的起来了。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
LOG=scratch/tools/p15-stack.log
ROUNDS=${1:-15}

for i in $(seq 1 "$ROUNDS"); do
  tickets=$(grep -ac 'ONE-TIME SCRATCH' "$LOG" || true)
  seed=$(grep -acE '^\[seed\]|^\[p15\]' "$LOG" || true)
  eda=$(docker ps --format '{{.Names}}' | grep -cE 'cda-h|cda-task|cda-unified' || true)
  fail=$(grep -ac 'ConflictError\|Traceback' "$LOG" || true)
  echo "t=$((i * 20))s seed_lines=$seed tickets=$tickets eda_containers=$eda err=$fail"
  if [ "$tickets" -ge 3 ] || [ "$fail" -ge 1 ]; then break; fi
  sleep 20
done

echo "== seed/p15 行 =="
grep -aE '^\[seed\]|^\[p15\]' "$LOG" | tail -10 | cut -c1-170
echo "== ONE-TIME 票据（尾 3 行）=="
grep -a 'ONE-TIME SCRATCH' "$LOG" | tail -3 | cut -c1-120
echo "== 错误尾部 =="
grep -a -A 3 'ConflictError' "$LOG" | tail -6 | cut -c1-170
echo "== 容器 =="
docker ps -a --format '{{.Names}} {{.Status}}' | head -8
