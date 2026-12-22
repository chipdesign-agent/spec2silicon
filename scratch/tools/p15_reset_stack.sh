#!/usr/bin/env bash
# P15 栈重置：终止隔离实例进程（按端口反查 pid，不用关键字 pkill 以免自匹配）、
# 精确删除本工具自己起的一次性隔离容器（按完整名字，不用全局 prune），再重新起栈。
set -uo pipefail
PY=/home/aw/.venvs/cda/bin/python
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
API_PORT=8101
LOG="$ROOT/scratch/tools/p15-stack.log"
cd "$ROOT" || exit 2

echo "== 终止占用 $API_PORT 的隔离实例 =="
PID=$(ss -ltnp "sport = :$API_PORT" 2>/dev/null | tail -n +2 | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2)
if [ -n "${PID:-}" ]; then
  kill "$PID"
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    sleep 3
    ss -ltn "sport = :$API_PORT" | tail -n +2 | grep -q . || break
  done
  echo "  已发送 SIGTERM pid=$PID，端口状态：$(ss -ltn "sport = :$API_PORT" | tail -n +2 | wc -l) 个监听"
else
  echo "  无进程占用"
fi

echo "== 精确删除一次性隔离容器（只动 cda-uni-*，逐个点名）=="
for name in $(docker ps -a --format '{{.Names}}' | grep '^cda-uni-' || true); do
  docker rm -f "$name" >/dev/null 2>&1 && echo "  removed $name" || echo "  FAILED $name"
done
echo "== 剩余容器 =="
docker ps -a --format '{{.Names}} {{.Status}}' | head -8

echo "== 重新起栈 =="
SUFFIX="$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
export CDA_IDE_CURSOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
mv -f "$LOG" "$LOG.attempt2" 2>/dev/null
: > "$LOG"
setsid nohup "$PY" -u scratch/tools/serve_unified_isolated.py \
  --host 127.0.0.1 --port "$API_PORT" --suffix "$SUFFIX" \
  --driver scratch.tools.p15_browser_seed:run --keep-live \
  >> "$LOG" 2>&1 < /dev/null &
echo "$SUFFIX" > "$ROOT/scratch/tools/p15-suffix.txt"
echo "api pid=$! suffix=$SUFFIX"
sleep 10
echo "== infra 容器标签核验（必须看不到 cda.managed）=="
docker ps -a --filter "name=cda-uni-" --format '{{.Names}}' | head -2 | while read -r n; do
  echo "  $n labels: $(docker inspect --format '{{.Config.Labels}}' "$n" 2>/dev/null | tr -d ' map[]')"
done
