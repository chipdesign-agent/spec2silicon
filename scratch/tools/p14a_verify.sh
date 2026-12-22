#!/usr/bin/env bash
# 复查：被台账指名的运行目录是否都还在；剩余 run-* 数量。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 1

echo "== 剩余 scratch/run-* 目录数 =="
find scratch -maxdepth 1 -type d -name 'run-*' | wc -l

echo "== 台账指名 82 个是否仍在（缺失则列出）=="
~/.venvs/cda/bin/python scratch/tools/p14a_check_cited.py

echo "== 关键证据文件抽查 =="
for f in scratch/p13_vpi/results.xml scratch/p13d/ruff_official.log scratch/tools/p14a_batch_probe.log; do
  if [ -e "$f" ]; then echo "  OK  $f"; else echo "  MISSING $f"; fi
done

echo "== df =="
df -h /mnt/c | tail -1
