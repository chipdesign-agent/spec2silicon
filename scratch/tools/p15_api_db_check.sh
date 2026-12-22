#!/usr/bin/env bash
# 确认 8101 API 是否还活着，以及它连的是哪个库（这决定抽屉能看到几条设计）。
set -uo pipefail

echo "== 端口监听 =="
ss -ltnp 2>/dev/null | grep -E ':(8100|8101)' || echo "  8100/8101 无监听（WSL 视角）"

echo
echo "== 相关进程 =="
ps -eo pid,etime,args | grep -E 'uvicorn|app.runtime|cda.*api' | grep -v grep | head -5

echo
echo "== 进程环境变量里的数据库名 =="
for pid in $(pgrep -f 'uvicorn|app.main|app.api' 2>/dev/null | head -3); do
  echo "  pid=$pid"
  tr '\0' '\n' < /proc/$pid/environ 2>/dev/null | grep -E '^CDA_(MYSQL|DB|DATABASE|UNIFIED)' | sed 's/^/    /'
done
