#!/usr/bin/env bash
# P6-e：只读探测隔离栈是否真的活着（进程、容器、日志、端口）。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
SUFFIX="$(cat "$ROOT/scratch/tools/p6e-suffix.txt" 2>/dev/null || echo none)"
echo "suffix=$SUFFIX"
echo "== pid 文件记录的进程 =="
ps -eo pid,etime,args 2>/dev/null | grep serve_unified_isolated | grep -v grep || echo "  (无 serve_unified_isolated 进程)"
echo "== 隔离容器 =="
docker ps -a --format '{{.Names}}\t{{.Status}}' 2>&1 | grep -E "cda-uni-.*${SUFFIX}" || echo "  (无本 suffix 容器)"
echo "== 监听 =="
ss -ltn 2>/dev/null | grep -E ':(8100|8101) ' || echo "  (8100/8101 未监听)"
echo "== 日志 =="
wc -c < "$ROOT/scratch/tools/p6e-stack.log"
tail -n 40 "$ROOT/scratch/tools/p6e-stack.log" | cut -c1-220
echo "== state 目录 =="
ls -la "$ROOT/scratch/unified-live-${SUFFIX}" 2>&1 | head -10
