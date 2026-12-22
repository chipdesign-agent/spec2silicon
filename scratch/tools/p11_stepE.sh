#!/usr/bin/env bash
# Phase 11 §11.3-4 步骤 E：真实不稳定样本必须被 regression.db 检出 flaky，
# 且 --update-baseline 必须被拒绝、既有基线不得被污染。
set -u
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p11-stepE.log
: > "$LOG"
cd "$REPO" || exit 1
PY=/home/aw/.venvs/cda/bin/python
export PYTHONPATH="$REPO"
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9

echo "== flaky_jitter.sv sha256 (before) ==" >> "$LOG"
sha256sum examples/async_fifo/bugs/flaky_jitter.sv >> "$LOG" 2>&1
sha256sum runs/baseline.json >> "$LOG" 2>&1
"$PY" "$REPO/scratch/tools/p11_baseline_head.py" >> "$LOG" 2>&1

echo "== regress.py --repeats 8 --update-baseline ==" >> "$LOG"
timeout 2400 "$PY" "$REPO/scripts/regress.py" \
    --design async_fifo \
    --test-id visible --test-id hidden \
    --seed 20261112 \
    --rtl async_fifo=bugs/flaky_jitter.sv \
    --repeats 8 \
    --update-baseline > "$REPO/out/p11_stepE_flaky.json" 2> "$REPO/out/p11_stepE_err.json"
echo "regress_exit=$?" >> "$LOG"
echo "-- stdout(head) --" >> "$LOG"
head -40 "$REPO/out/p11_stepE_flaky.json" >> "$LOG" 2>&1
echo "-- stderr(json) --" >> "$LOG"
cat "$REPO/out/p11_stepE_err.json" >> "$LOG" 2>&1

echo "== flaky_jitter.sv sha256 (after) ==" >> "$LOG"
sha256sum examples/async_fifo/bugs/flaky_jitter.sv >> "$LOG" 2>&1
sha256sum runs/baseline.json >> "$LOG" 2>&1
"$PY" "$REPO/scratch/tools/p11_flaky_probe.py" >> "$LOG" 2>&1
"$PY" "$REPO/scratch/tools/p11_baseline_head.py" >> "$LOG" 2>&1
echo "== leftovers ==" >> "$LOG"
docker ps -a --format '{{.Names}} {{.Status}}' | grep -v '^.* Up ' >> "$LOG" 2>&1
tail -80 "$LOG"
