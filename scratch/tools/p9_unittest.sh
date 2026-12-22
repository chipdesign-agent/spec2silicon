#!/usr/bin/env bash
# Phase 9：本地（WSL）跑受影响的单元测试 + ruff。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p9-unittest.log
: > "$LOG"
cd "$REPO" || exit 1
PY=none
for c in /home/aw/.venvs/cda/bin/python "$REPO/.venv/bin/python"; do
  if [ -x "$c" ]; then PY=$c; break; fi
done
echo "python=$PY" >> "$LOG"
echo "== pytest unit (full) ==" >> "$LOG"
"$PY" -m pytest tests/unit -q -p no:cacheprovider >> "$LOG" 2>&1
echo "pytest_exit=$?" >> "$LOG"
echo "== ruff ==" >> "$LOG"
"$PY" -m ruff check app tests 2>&1 | tail -20 >> "$LOG"
echo "ruff_exit=${PIPESTATUS[0]}" >> "$LOG"
tail -40 "$LOG"
