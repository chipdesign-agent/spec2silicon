#!/usr/bin/env bash
# 提取失败正文；再用「只还原我今天改动的文件」对照，判定红测归属。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
LOG=scratch/tools/p15-vitest.log

echo "== 失败正文（每个 FAIL 后 25 行，压掉堆栈）=="
awk '/^ FAIL /{n=25} n>0{print; n--}' "$LOG" \
  | grep -avE '^\s+at |^\s*$' | cut -c1-180 | head -90
