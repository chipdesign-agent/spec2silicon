#!/usr/bin/env bash
# 看 PhysicalDesignView 失败处实际渲染出来的段落文本。
set -eu
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=scratch/tools/p14/web_test.log
sed 's/\x1b\[[0-9;]*m//g' "$LOG" > "$LOG.plain"
echo "--- around 917 ---"
sed -n '940,1000p' "$LOG.plain"
echo "--- around 1195 (compact) ---"
sed -n '1218,1270p' "$LOG.plain"
