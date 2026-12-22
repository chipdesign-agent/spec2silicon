#!/usr/bin/env bash
# 只重启隔离统一实例（同源前端边缘 8100 保持在跑），换一个新 suffix 避免复用半截环境。
set -uo pipefail
PY=/home/aw/.venvs/cda/bin/python
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
SUFFIX="$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
API_PORT=8101
LOG="$ROOT/scratch/tools/p15-stack.log"

cd "$ROOT" || exit 2

# 上一轮失败的残留：进程若还在先按端口反查精确终止（不用关键字 pkill，避免自匹配）。
OLD=$(ss -ltnp "sport = :$API_PORT" 2>/dev/null | tail -n +2 | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2)
if [ -n "${OLD:-}" ]; then
  echo "先终止占用 $API_PORT 的旧实例 pid=$OLD"
  kill "$OLD" 2>/dev/null
  sleep 3
fi

export CDA_IDE_CURSOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
mv -f "$LOG" "$LOG.attempt1" 2>/dev/null
: > "$LOG"
setsid nohup "$PY" -u scratch/tools/serve_unified_isolated.py \
  --host 127.0.0.1 --port "$API_PORT" \
  --suffix "$SUFFIX" \
  --driver scratch.tools.p15_browser_seed:run \
  --keep-live \
  >> "$LOG" 2>&1 < /dev/null &
echo "$SUFFIX" > "$ROOT/scratch/tools/p15-suffix.txt"
echo "api pid=$! suffix=$SUFFIX port=$API_PORT"

for i in $(seq 1 24); do
  sleep 20
  READY=$(grep -c '独立统一执行实例已就绪' "$LOG")
  TICKETS=$(grep -c 'ONE-TIME SCRATCH' "$LOG")
  FAIL=$(grep -c 'RuntimeError\|Traceback' "$LOG")
  echo "t=$((i * 20))s ready=$READY tickets=$TICKETS err_lines=$FAIL"
  # 票据由 driver 在真实受管种子跑完后签，必须等到有票才算能走查。
  if [ "$TICKETS" -ge 3 ] || [ "$FAIL" -ge 1 ]; then break; fi
done
echo "== 日志尾部 =="
tail -n 18 "$LOG" | cut -c1-170
