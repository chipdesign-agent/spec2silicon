#!/usr/bin/env bash
# Phase 10 诊断：解开失败任务的 formal-history.zip，看 sby 原生产物到底停在哪一步。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p10-formaldiag.log
: > "$LOG"
for run in run-20261213T082021Z-56de4d1d96cf4a849f233039c028ef4c \
           run-20261213T082025Z-778301418c1a4176af7e96605d9278fa \
           run-20261213T082340Z-e81e18e1db9342b8ade241a3552908af; do
  ZIP="$REPO/artifacts/$run/history/v0001/formal-history.zip"
  DIR="/home/aw/cda-p10-hist/$run"
  echo "===== $run =====" >> "$LOG"
  rm -rf "$DIR"; mkdir -p "$DIR"
  unzip -o -q "$ZIP" -d "$DIR" >> "$LOG" 2>&1
  echo "-- tree --" >> "$LOG"
  find "$DIR" -maxdepth 3 | sed "s|$DIR|.|g" >> "$LOG" 2>&1
  echo "-- status 原文 --" >> "$LOG"
  find "$DIR" -name status -exec sh -c 'echo "[$1]"; cat -A "$1"' _ {} \; >> "$LOG" 2>&1
  echo "-- 顶层日志尾部 --" >> "$LOG"
  find "$DIR" -maxdepth 2 \( -name '*.txt' -o -name '*.log' \) | while read -r f; do
    echo "--- $f" >> "$LOG"; tail -25 "$f" >> "$LOG" 2>&1
  done
done
tail -120 "$LOG"
