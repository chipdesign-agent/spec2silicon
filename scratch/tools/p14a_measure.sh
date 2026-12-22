#!/usr/bin/env bash
# 清理前先量：哪些目录真的占空间，哪些是 PROGRESS.md 指名的证据。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== 顶层占用 ==="
for d in scratch runs out artifacts web/dist .venv .ruff_cache .pytest_cache; do
  [ -e "$d" ] && du -sh "$d" 2>/dev/null
done
echo "=== scratch 前 15 大子项 ==="
du -sh scratch/* 2>/dev/null | sort -rh | head -15
echo "=== scratch 里 run-* 数量 ==="
ls -d scratch/run-* 2>/dev/null | wc -l
echo "=== sim_build 目录 ==="
find . -maxdepth 3 -type d -name 'sim_build' 2>/dev/null | head -20
