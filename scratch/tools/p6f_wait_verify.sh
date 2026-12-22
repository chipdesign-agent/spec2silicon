#!/usr/bin/env bash
# 轮询 P6-f 后端门禁（scripts/verify.py）是否结束，并打印真实计数。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2

LOG=scratch/tools/p6f_verify_gate.log
for i in $(seq 1 40); do
  if ! pgrep -f 'scripts/verify.py' >/dev/null 2>&1; then
    echo "verify.py 已结束（第 ${i} 次轮询）"
    break
  fi
  sleep 10
done
if pgrep -f 'scripts/verify.py' >/dev/null 2>&1; then
  echo "verify.py 仍在运行（已轮询 40 次）"
fi

echo "=== 各阶段退出码 ==="
grep -nE '退出码|== 门禁|ALL PASS|FAIL' "$LOG" | tail -20
echo
echo "=== fifo-verify 的真实仿真计数 ==="
grep -nE '"tests"|"failures"|"skipped"|"verdict"|"results_xml"|"results_checksum"' "$LOG" | head -10
echo
echo "=== p55-gate 单测/replay 汇总 ==="
grep -nE 'passed in [0-9.]+s|可修复|负例|修复率|gate 通过|门禁通过|==' "$LOG" | tail -25
echo
echo "=== 日志末尾 15 行 ==="
tail -15 "$LOG"
