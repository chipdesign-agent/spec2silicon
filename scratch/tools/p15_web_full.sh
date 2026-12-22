#!/usr/bin/env bash
# 全量前端验证：typecheck → vitest → build，日志落工作区内便于引用。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/web || exit 2
OUT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools

echo "== typecheck =="
npx tsc --noEmit -p tsconfig.json > "$OUT/p15-tsc.log" 2>&1
echo "exit=$? lines=$(wc -l < "$OUT/p15-tsc.log")"
tail -15 "$OUT/p15-tsc.log"

echo
echo "== vitest（全量）=="
npx vitest run > "$OUT/p15-vitest.log" 2>&1
echo "exit=$?"
grep -aE 'Test Files|Tests |FAIL ' "$OUT/p15-vitest.log" | tail -25
