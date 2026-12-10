#!/usr/bin/env bash
# 起常驻隔离栈（v3 API + Worker + 一次性 MySQL/MinIO + cda-eda 受管镜像），
# 进程内跑浏览器种子（真实 FAILED 父 Run + PROPOSED 提案），随后 --keep-live 常驻。
# 用 setsid + 绝对日志路径 + </dev/null，避免 WSL 会话回收把后台进程带走。
set -uo pipefail

PY=/home/aw/.venvs/cda/bin/python
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
SUFFIX=b5acce550001
API_PORT=8101
LOG="$ROOT/scratch/tools/browser-stack.log"

cd "$ROOT" || exit 2
: > "$LOG"

setsid "$PY" -u scratch/tools/serve_unified_isolated.py \
  --host 127.0.0.1 --port "$API_PORT" \
  --suffix "$SUFFIX" \
  --driver scratch.tools.mr_browser_seed:run \
  --keep-live \
  >> "$LOG" 2>&1 < /dev/null &
PID=$!
echo "stack pid=$PID suffix=$SUFFIX port=$API_PORT log=$LOG"
echo "$PID" > "$ROOT/scratch/tools/browser-stack.pid"
