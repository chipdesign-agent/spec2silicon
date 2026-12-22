#!/bin/bash
# P13 新增单测 + 改动文件 ruff。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "===== ruff ====="
/home/aw/.local/bin/uv tool run --offline ruff check \
  app/tools/eda/cycle_trace.py app/verification/cycle_recorder.py \
  app/verification/drivers.py examples/fifo/verification/fifo_test.py \
  scripts/p55_gate.py tests/unit/test_cycle_recorder.py 2>&1 | tail -20
echo "===== 新增单测 ====="
~/.venvs/cda/bin/python -m pytest tests/unit/test_cycle_recorder.py -q 2>&1 | tail -25
