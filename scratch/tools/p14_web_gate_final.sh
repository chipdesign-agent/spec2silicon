#!/usr/bin/env bash
# 行尾还原后重跑前端门禁，让落盘证据覆盖最终文件树。
# 先把上一轮的日志归档，避免 summary.txt 跨轮次累加造成读数歧义。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
LOG=scratch/tools/p14

if [ -f "$LOG/summary.txt" ]; then
  mkdir -p "$LOG/prev"
  cp "$LOG/summary.txt" "$LOG/prev/summary.$(date -u +%Y%m%dT%H%M%SZ).txt"
  rm -f "$LOG/summary.txt"
fi

bash scratch/tools/p14_web_gate.sh
echo "=== final summary ==="
cat "$LOG/summary.txt"
