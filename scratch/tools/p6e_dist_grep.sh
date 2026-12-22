#!/usr/bin/env bash
# 确认已构建的前端产物里确实包含 P6 的翻页/截断文案（避免走查时才发现是旧包）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/web/dist 2>/dev/null || { echo "没有 web/dist"; exit 1; }
for needle in "Load older events" "recorded events" "Load more runs" "matching the current filters" "Persistent notifications" "NOT_PUBLISHED" "No coverage artifacts"; do
  hits=$(grep -rlF "$needle" assets 2>/dev/null | head -2 | tr '\n' ' ')
  printf '%-34s -> %s\n' "$needle" "${hits:-（未找到）}"
done
