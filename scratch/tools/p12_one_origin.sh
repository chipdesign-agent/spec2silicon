#!/bin/bash
# 取证：openroad 原始日志里 one_ 第一次出现的位置与上下文。
RUN=${1:-run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b}
F=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts/$RUN/report_router_rpt/v0001/report_router.rpt
ls -la "$F" 2>/dev/null || F=$(ls /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts/$RUN/report_router_rpt/v0001/*report_router.rpt)
grep -n "one_" "$F" | head -10
echo "--- 上下文 ---"
grep -n -B3 -A3 "one_" "$F" | head -30
