#!/usr/bin/env bash
# PowerShell 重定向写出的日志常是 UTF-16LE，grep 直接看不到；这里脱 NUL 后再取尾部。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools || exit 2
for f in web_test_p6b web_test_p6c web_test_p6d web_typecheck_p6b web_typecheck_p6c web_typecheck_p6d web_build_p6; do
  echo "----- $f.log（$(wc -c < "$f.log" 2>/dev/null || echo 0) 字节）-----"
  tr -d '\000' < "$f.log" 2>/dev/null | tail -n 14 | cut -c1-170
  echo
done
