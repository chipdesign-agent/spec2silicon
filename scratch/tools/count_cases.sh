#!/usr/bin/env bash
# 统计若干测试文件的用例数（含参数化展开）
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
PY=/home/aw/.venvs/cda/bin/python
for f in "$@"; do
  n=$("$PY" -m pytest "$f" --collect-only -q 2>/dev/null | grep -c '::')
  printf '%-56s %s\n' "$f" "$n"
done
