#!/usr/bin/env bash
# P15 浏览器验收：起常驻隔离统一实例（真 MySQL/MinIO/受管容器 + v3 API + Worker）+ 同源前端边缘。
# 密钥随机生成、不落仓库文件、不回显内容；端口固定 8101(API) / 8100(edge) 与票据夹具口径一致。
set -uo pipefail

PY=/home/aw/.venvs/cda/bin/python
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
SUFFIX="$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
API_PORT=8101
EDGE_PORT=8100
LOG="$ROOT/scratch/tools/p15-stack.log"
EDGE_LOG="$ROOT/scratch/tools/p15-edge.log"

cd "$ROOT" || exit 2
: > "$LOG"
: > "$EDGE_LOG"

echo "== 端口占用预检（8100/8101 必须空闲，否则会连到旧的 P6-e 实例）=="
for port in "$EDGE_PORT" "$API_PORT"; do
  holder=$(ss -ltnp "sport = :$port" 2>/dev/null | tail -n +2 | head -1 | cut -c1-100)
  echo "  :$port ${holder:-空闲}"
done

export CDA_IDE_CURSOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
echo "cursor key chars=${#CDA_IDE_CURSOR_KEY}（不回显内容）"

setsid nohup "$PY" -u scratch/tools/serve_unified_isolated.py \
  --host 127.0.0.1 --port "$API_PORT" \
  --suffix "$SUFFIX" \
  --driver scratch.tools.p15_browser_seed:run \
  --keep-live \
  >> "$LOG" 2>&1 < /dev/null &
echo "$SUFFIX" > "$ROOT/scratch/tools/p15-suffix.txt"
echo "api pid=$! suffix=$SUFFIX port=$API_PORT log=$LOG"

setsid nohup "$PY" -u scripts/serve_web.py \
  --dist web/dist --host 127.0.0.1 --port "$EDGE_PORT" \
  --v3-upstream "http://127.0.0.1:$API_PORT" \
  >> "$EDGE_LOG" 2>&1 < /dev/null &
echo "edge pid=$! port=$EDGE_PORT log=$EDGE_LOG"

sleep 8
echo "== 进程 =="
pgrep -af serve_unified_isolated | head -1 | cut -c1-110
pgrep -af serve_web.py | head -1 | cut -c1-110
echo "== api 日志尾部 =="
tail -n 12 "$LOG" | cut -c1-160
echo "== edge 日志尾部 =="
tail -n 6 "$EDGE_LOG" | cut -c1-160
