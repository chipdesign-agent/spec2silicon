#!/usr/bin/env bash
# P6-e 走查前检查：前端产物是否比源码新、票据是否已续签。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
echo "== dist vs src =="
find web/dist -maxdepth 2 -name 'index.html' -printf '%TY-%Tm-%Td %TH:%TM  %p\n' 2>/dev/null
NEWEST_SRC=$(find web/src -newer web/dist/index.html -name '*.ts*' 2>/dev/null | head -5)
echo "比 dist 更新的源码文件：${NEWEST_SRC:-（无）}"
echo "== 票据 =="
grep -c 'ONE-TIME SCRATCH' scratch/tools/p6e-stack.log
grep 'ONE-TIME SCRATCH' scratch/tools/p6e-stack.log | tail -4 | cut -c1-140
echo "== 轮次日志 =="
grep -n '轮票据已签发' scratch/tools/p6e-stack.log | tail -3
echo "== 进程 =="
pgrep -af serve_unified_isolated | head -1 | cut -c1-120
pgrep -af serve_web.py | head -1 | cut -c1-120
