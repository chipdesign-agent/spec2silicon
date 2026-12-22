#!/usr/bin/env bash
# 找那张七列 Run 表：列出所有 <th> 组，按列数排序。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/web/src || exit 2

grep -rn '<th' --include=*.tsx . | grep -v '\.test\.' \
  | awk -F: '{ n=gsub(/<th/,"<th",$0); if (n>=5) print n"\t"$0 }' \
  | sort -rn | head -14 | cut -c1-230
