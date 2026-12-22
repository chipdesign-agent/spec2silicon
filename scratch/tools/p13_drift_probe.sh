#!/usr/bin/env bash
# P13 记账取证：指纹闭包漂移 + 真实失败证据落盘结果。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== closure check ==="
~/.venvs/cda/bin/python scratch/tools/p13_closure_check.py 2>&1 | tail -30
echo "=== fw_exp_both.log (cycle_trace 相关行) ==="
grep -n 'cycle_trace\|failure_window\|ok=\|verdict' scratch/tools/fw_exp_both.log | tail -12
