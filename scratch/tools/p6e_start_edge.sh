#!/usr/bin/env bash
# P6-e：起同源边缘（静态 web/dist + 反代 /api/v3 → 隔离实例）。
set -uo pipefail
PY=/home/aw/.venvs/cda/bin/python
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG="$ROOT/scratch/tools/p6e-edge.log"
cd "$ROOT" || exit 2
: > "$LOG"
export CDA_V3_UPSTREAM=http://127.0.0.1:8101
setsid nohup "$PY" -u scripts/serve_web.py --dist web/dist --host 127.0.0.1 --port 8100 \
  >> "$LOG" 2>&1 < /dev/null &
sleep 6
echo "== edge 进程 =="
pgrep -f serve_web.py | head -3
echo "== 监听 =="
ss -ltn 2>/dev/null | grep -E ':(8100|8101) ' || echo "  (未监听)"
echo "== 边缘日志 =="
tail -n 6 "$LOG" | cut -c1-200
echo "== 静态根 =="
curl -s -o /dev/null -w 'GET / -> %{http_code}\n' http://127.0.0.1:8100/
