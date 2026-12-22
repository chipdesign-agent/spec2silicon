#!/usr/bin/env bash
# Phase 9：单独跑真实 formal fifo_all（绝对路径，避开 /mnt/c 上相对 sys.path 的偶发解析失败）。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p9-formal.log
PY=/home/aw/.venvs/cda/bin/python
: > "$LOG"
cd "$REPO" || exit 1
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:formal
for attempt in 1 2; do
  echo "== attempt $attempt ==" >> "$LOG"
  "$PY" "$REPO/scratch/tools/eda.py" formal fifo_all --probe-first \
    > "$REPO/out/p9_formal_fifo_all.json" 2>> "$LOG"
  code=$?
  echo "formal_exit=$code" >> "$LOG"
  if [ "$code" -ne 1 ] || [ -s "$REPO/out/p9_formal_fifo_all.json" ]; then
    break
  fi
  sleep 3
done
echo "== summary ==" >> "$LOG"
"$PY" "$REPO/scratch/tools/p9_show_formal.py" >> "$LOG" 2>&1
echo "summary_exit=$?" >> "$LOG"
tail -40 "$LOG"
