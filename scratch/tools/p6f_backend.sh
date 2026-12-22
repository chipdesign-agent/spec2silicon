#!/usr/bin/env bash
# P6-f 记账用：在当前工作树上重跑后端门禁，输出留档（UTF-8，便于事后核对）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
PY=/home/aw/.venvs/cda/bin/python
LOG=scratch/tools/p6f_backend_unit.log
"$PY" -m pytest tests/unit -q > "$LOG" 2>&1
echo "unit_exit=$?"
tail -n 6 "$LOG"
LOG2=scratch/tools/p6f_verify_gate.log
"$PY" scripts/verify.py --only fifo-verify --only p55-gate > "$LOG2" 2>&1
echo "verify_exit=$?"
tail -n 12 "$LOG2"
