#!/usr/bin/env bash
# Phase 9 收尾门禁：cover_hits 重构后重跑全量单元 + ruff + 相关集成。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p9-gates.log
PY=/home/aw/.venvs/cda/bin/python
: > "$LOG"
cd "$REPO" || exit 1

echo "== pytest unit (full) ==" >> "$LOG"
"$PY" -m pytest tests/unit -q -p no:cacheprovider >> "$LOG" 2>&1
echo "pytest_unit_exit=$?" >> "$LOG"

echo "== pytest integration (p4 gates) ==" >> "$LOG"
"$PY" -m pytest tests/integration/test_p4_blocked_gates.py tests/integration/test_p4_real_execution.py -q -p no:cacheprovider >> "$LOG" 2>&1
echo "pytest_int_exit=$?" >> "$LOG"

echo "== ruff ==" >> "$LOG"
UVX_BIN=/home/aw/.local/bin/uvx
"$UVX_BIN" ruff@0.17.6 check app tests >> "$LOG" 2>&1
echo "ruff_exit=$?" >> "$LOG"

echo "== exits ==" >> "$LOG"
tail -60 "$LOG"
