#!/usr/bin/env bash
# 只读检查隔离栈状态：进程存活、日志尾部、seed 是否落盘、端口监听。
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PIDF="$ROOT/scratch/tools/browser-stack.pid"
LOG="$ROOT/scratch/tools/browser-stack.log"
SEED="$ROOT/scratch/mr_browser_seed.json"

if [ -f "$PIDF" ]; then
  PID="$(cat "$PIDF")"
  if kill -0 "$PID" 2>/dev/null; then echo "STATUS=RUNNING pid=$PID"; else echo "STATUS=DEAD pid=$PID"; fi
else
  echo "STATUS=NO_PIDFILE"
fi

echo "--- containers ---"
docker ps --format '{{.Names}} {{.Status}}' 2>&1 | grep -E 'cda-uni|cda-eda' || echo "(none running)"

echo "--- listen 8101 ---"
ss -ltn 2>/dev/null | grep -E ':8101\b' || echo "(not listening)"

echo "--- seed file ---"
if [ -f "$SEED" ]; then echo "SEED EXISTS"; else echo "SEED MISSING"; fi

echo "--- log tail ---"
tail -n 40 "$LOG" 2>&1
echo "DONE"
