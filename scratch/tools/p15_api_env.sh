#!/usr/bin/env bash
# 8101 进程连的是哪个 MySQL 库名（决定抽屉能看到几条设计）。
set -uo pipefail
for pid in 17493 16552; do
  echo "== pid=$pid =="
  cmd=$(tr '\0' ' ' < /proc/$pid/cmdline 2>/dev/null)
  echo "  cmdline: ${cmd:0:160}"
  tr '\0' '\n' < /proc/$pid/environ 2>/dev/null \
    | grep -E '^(CDA_|DATABASE|MYSQL)' | sed 's/^/  /'
done
