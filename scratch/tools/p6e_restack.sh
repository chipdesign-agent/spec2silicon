#!/usr/bin/env bash
# P6-e：收掉上一版驱动留下的栈，用新驱动（全闭环造量 + 票据续签）重启。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
UV=/home/aw/.local/bin/uv
PY=/home/aw/.venvs/cda/bin/python
LOG="$PWD/scratch/tools/p6e-stack.log"

echo "== ruff =="
"$UV" tool run --offline ruff check scratch/tools/p6e_seed_driver.py 2>&1 | tail -n 15

echo "== 收旧栈 =="
PIDS="$(pgrep -f serve_unified_isolated || true)"
echo "pids=[${PIDS:-none}]"
[ -n "${PIDS:-}" ] && kill -TERM $PIDS 2>/dev/null
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
  sleep 3
  LEFT="$(pgrep -f serve_unified_isolated || true)"
  [ -z "${LEFT:-}" ] && break
done
echo "剩余进程=[${LEFT:-none}]"
docker ps -a --format '{{.Names}}\t{{.Status}}' | grep -E 'cda-uni-' || echo "  (无隔离容器)"

echo "== 起新栈 =="
SUFFIX="$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
export CDA_IDE_CURSOR_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
echo "suffix=$SUFFIX"
: > "$LOG"
setsid nohup "$PY" -u scratch/tools/serve_unified_isolated.py \
  --host 127.0.0.1 --port 8101 --suffix "$SUFFIX" \
  --driver scratch.tools.p6e_seed_driver:run --keep-live \
  >> "$LOG" 2>&1 < /dev/null &
for i in 1 2 3 4 5 6; do
  sleep 10
  if pgrep -f serve_unified_isolated >/dev/null; then
    echo "存活 t=$((i*10))s：$(pgrep -f serve_unified_isolated | tr '\n' ' ')"
  else
    echo "已退出 t=$((i*10))s"; tail -n 20 "$LOG" | cut -c1-200; exit 1
  fi
done
echo "$SUFFIX" > scratch/tools/p6e-suffix.txt
echo "== 容器 =="
docker ps --format '{{.Names}}\t{{.Status}}' | grep -E 'cda-uni-' || echo "  (还没起来)"
echo "== 日志头部 =="
head -n 12 "$LOG" | cut -c1-160
