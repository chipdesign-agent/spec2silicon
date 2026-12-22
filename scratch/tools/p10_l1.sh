#!/usr/bin/env bash
# Phase 10 L1（async_fifo）真实回归：先不叠覆盖率，确认 results.xml 真出数。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p10-l1.log
OUT=$REPO/out/p10_l1_async_fifo.json
: > "$LOG"
cd "$REPO" || exit 1
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
echo "== run_ladder --design async_fifo (visible+hidden, seed 20261112, repeats 3) ==" >> "$LOG"
timeout 1500 "$PY" "$REPO/scripts/run_ladder.py" \
  --design async_fifo --seed 20261112 --repeats 3 --json > "$OUT" 2>> "$LOG"
echo "ladder_exit=$?" >> "$LOG"
echo "== json ==" >> "$LOG"
cat "$OUT" >> "$LOG" 2>&1
echo "== new containers ==" >> "$LOG"
docker ps -a --format '{{.Names}} {{.Image}} {{.Status}}' >> "$LOG" 2>&1
tail -80 "$LOG"
