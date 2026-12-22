#!/usr/bin/env bash
# Phase 9 §9.4-5：真实注入 M01/M07 跑 fifo_bmc，期望 FAIL + trace.vcd。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p9-mutant.log
PY=/home/aw/.venvs/cda/bin/python
: > "$LOG"
cd "$REPO" || exit 1
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:formal
"$PY" "$REPO/scratch/tools/p9_mutant_formal.py" > "$REPO/out/p9_mutant_formal.json" 2>> "$LOG"
echo "mutant_exit=$?" >> "$LOG"
sed -i 's/\r$//' "$REPO/out/p9_mutant_formal.json"
echo "== json ==" >> "$LOG"
cat "$REPO/out/p9_mutant_formal.json" >> "$LOG" 2>&1
echo "== golden untouched ==" >> "$LOG"
sha256sum "$REPO/examples/fifo/rtl/fifo.sv" >> "$LOG" 2>&1
git -C "$REPO" status --short examples/fifo/rtl/fifo.sv >> "$LOG" 2>&1
tail -60 "$LOG"
