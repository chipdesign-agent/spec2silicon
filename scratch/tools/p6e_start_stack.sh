#!/usr/bin/env bash
# P6-e：起常驻隔离统一实例（真 MySQL/MinIO/受管容器 + v3 API + Worker）。
# 与 start_browser_stack.sh 的差别只有两点：
#   1) 导出 CDA_IDE_CURSOR_KEY —— 没有它服务端刻意不发游标，翻页路径无法在真实实例上验证；
#   2) 换新 suffix，避免复用 2026-12-08 那个已过期会话的一次性库。
# 密钥随机生成、不落仓库文件、不回显内容。
set -uo pipefail

PY=/home/aw/.venvs/cda/bin/python
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
SUFFIX="$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
API_PORT=8101
LOG="$ROOT/scratch/tools/p6e-stack.log"

cd "$ROOT" || exit 2
: > "$LOG"

export CDA_IDE_CURSOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
echo "cursor key chars=${#CDA_IDE_CURSOR_KEY}（不回显内容）"

setsid nohup "$PY" -u scratch/tools/serve_unified_isolated.py \
  --host 127.0.0.1 --port "$API_PORT" \
  --suffix "$SUFFIX" \
  --driver scratch.tools.p6e_seed_driver:run \
  --keep-live \
  >> "$LOG" 2>&1 < /dev/null &
PID=$!
echo "$SUFFIX" > "$ROOT/scratch/tools/p6e-suffix.txt"
echo "stack pid=$PID suffix=$SUFFIX port=$API_PORT log=$LOG"

# 会话在启动期保持存活，避免 wsl bash -c 退出把新建进程一起带走。
for i in 1 2 3 4 5 6; do
  sleep 10
  BYTES=$(wc -c < "$LOG")
  ALIVE=$(pgrep -f serve_unified_isolated | head -1)
  echo "t=${i}0s log_bytes=$BYTES pid=${ALIVE:-dead}"
  if [ -n "${ALIVE:-}" ] && [ "$BYTES" -gt 0 ]; then
    break
  fi
done
echo "== 日志尾部 =="
tail -n 25 "$LOG" | cut -c1-200
