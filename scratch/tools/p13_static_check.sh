#!/bin/bash
# P13 静态自检：ruff + 语法编译（不执行任何仿真）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "===== ruff（本轮改动文件）====="
/home/aw/.local/bin/uv tool run --offline ruff check \
  app/tools/eda/cycle_trace.py app/verification/cycle_recorder.py \
  app/verification/drivers.py examples/fifo/verification/fifo_test.py \
  scratch/tools/p13_evidence_run.py 2>&1 | tail -20
echo "===== 语法编译 ====="
~/.venvs/cda/bin/python -m py_compile \
  app/tools/eda/cycle_trace.py app/verification/cycle_recorder.py \
  app/verification/drivers.py examples/fifo/verification/fifo_test.py \
  && echo "py_compile OK"
echo "===== fifo 测试台用例数与装饰器 ====="
grep -c '^@cocotb.test()' examples/fifo/verification/fifo_test.py
grep -c '^@_capturing' examples/fifo/verification/fifo_test.py
