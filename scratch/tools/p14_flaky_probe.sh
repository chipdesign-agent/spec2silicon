#!/usr/bin/env bash
# 全量前端单测跑两轮，判断 reports 两个套件是否是跨文件顺序/资源竞争导致的抖动。
set -eu
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
for round in 1 2; do
  echo "===== round $round ====="
  npm --prefix web run test -- --run 2>&1 | sed 's/\x1b\[[0-9;]*m//g' \
    | grep -E 'FAIL|Test Files |Tests  ' | head -20
done
