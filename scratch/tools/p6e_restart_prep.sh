#!/usr/bin/env bash
# P6-e：先 lint/语法自检新驱动，再收掉当前只有种子的栈（换 driver 必须重启）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
UV=/home/aw/.local/bin/uv
echo "== ruff (scratch 驱动与隔离脚本) =="
"$UV" tool run --offline ruff check scratch/tools/p6e_seed_driver.py scratch/tools/serve_unified_isolated.py 2>&1 | tail -n 20
echo "== 收掉旧栈 =="
PIDS="$(pgrep -f serve_unified_isolated || true)"
echo "pids=[${PIDS:-none}]"
if [ -n "${PIDS:-}" ]; then
  kill -TERM $PIDS 2>/dev/null || true
  for i in 1 2 3 4 5 6 7 8 9 10; do
    sleep 3
    LEFT="$(pgrep -f serve_unified_isolated || true)"
    [ -z "${LEFT:-}" ] && break
  done
  echo "剩余进程=[${LEFT:-none}]"
fi
echo "== 容器 =="
docker ps -a --format '{{.Names}}\t{{.Status}}' 2>&1 | grep -E 'cda-uni-' || echo "  (无隔离容器)"
