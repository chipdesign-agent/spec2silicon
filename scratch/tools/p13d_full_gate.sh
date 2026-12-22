#!/bin/bash
# P13-d 全量门禁：后端单测 + ruff + 红线门禁（fifo 真仿真 + p55-gate 红线4/replay 基准）。
# 输出全部落盘，便于 PROGRESS.md 引用真实结果。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export CHIPDESIGN_ENV_FILE=''
PY=~/.venvs/cda/bin/python
LOG=scratch/tools/p13d

mkdir -p "$LOG"

echo "### [1/4] pytest tests/unit"
"$PY" -m pytest tests/unit -q > "$LOG/unit.log" 2>&1
echo "unit_exit=$? $(tail -n 1 "$LOG/unit.log")"

echo "### [2/4] ruff app tests scripts"
/home/aw/.local/bin/uv tool run --offline ruff check app tests scripts > "$LOG/ruff.log" 2>&1
echo "ruff_exit=$? $(tail -n 1 "$LOG/ruff.log")"

echo "### [3/4] verify fifo-verify (真实仿真)"
"$PY" scripts/verify.py --only fifo-verify > "$LOG/fifo_verify.log" 2>&1
echo "fifo_verify_exit=$? $(tail -n 1 "$LOG/fifo_verify.log")"

echo "### [4/4] verify p55-gate (红线4 基线 + replay 基准)"
"$PY" scripts/verify.py --only p55-gate > "$LOG/p55_gate.log" 2>&1
echo "p55_gate_exit=$?"
tail -n 25 "$LOG/p55_gate.log"
echo "ALL_DONE"
