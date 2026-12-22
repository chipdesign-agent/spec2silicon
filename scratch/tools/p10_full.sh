#!/usr/bin/env bash
# Phase 10 §10.4-5：一次批次覆盖 L0-L4 六设计，汇总表数字全部回读自 Artifact。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p10-full.log
OUT=$REPO/out/p10_full_ladder.json
: > "$LOG"
cd "$REPO" || exit 1
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
echo "== run_ladder 六设计 x visible+hidden x seed 20261112 x repeats 3 ==" >> "$LOG"
timeout 1700 "$PY" "$REPO/scripts/run_ladder.py" \
  --design fifo --design async_fifo --design apb --design uart --design spi --design axi_lite \
  --seed 20261112 --repeats 3 --json > "$OUT" 2>> "$LOG"
echo "ladder_exit=$?" >> "$LOG"
echo "== summary ==" >> "$LOG"
"$PY" "$REPO/scratch/tools/p10_show.py" p10_full_ladder.json >> "$LOG" 2>&1
echo "show_exit=$?" >> "$LOG"
echo "== leftovers ==" >> "$LOG"
docker ps -a --format '{{.Names}} {{.Status}}' | grep -cv 'Up ' >> "$LOG" 2>&1
tail -50 "$LOG"
