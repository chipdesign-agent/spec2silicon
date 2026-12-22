#!/usr/bin/env bash
# Phase 10 §10.4-2 后半：注入后必须能恢复 —— 同一批设计跑 golden RTL，必须全 PASS。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p10-restore.log
: > "$LOG"
cd "$REPO" || exit 1
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
timeout 1650 "$PY" "$REPO/scripts/run_ladder.py" \
  --design async_fifo --design apb --design uart --design spi --design axi_lite \
  --seed 20261112 --repeats 3 --json > "$REPO/out/p10_restore_ladder.json" 2>> "$LOG"
echo "ladder_exit=$?" >> "$LOG"
"$PY" "$REPO/scratch/tools/p10_show.py" p10_restore_ladder.json >> "$LOG" 2>&1
tail -45 "$LOG"
