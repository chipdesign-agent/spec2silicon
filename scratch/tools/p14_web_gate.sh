#!/usr/bin/env bash
# P14 前端门禁：vitest + tsc --noEmit + vite build，全部落盘。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
LOG=scratch/tools/p14
mkdir -p "$LOG"

echo "==> npm run test (vitest run)"
npm --prefix web run test -- --run > "$LOG/web_test.log" 2>&1
echo "web_test_exit=$?" | tee -a "$LOG/summary.txt"
tail -25 "$LOG/web_test.log"

echo "==> npm run typecheck"
npm --prefix web run typecheck > "$LOG/web_typecheck.log" 2>&1
echo "web_typecheck_exit=$?" | tee -a "$LOG/summary.txt"
tail -25 "$LOG/web_typecheck.log"

echo "==> npm run build"
npm --prefix web run build > "$LOG/web_build.log" 2>&1
echo "web_build_exit=$?" | tee -a "$LOG/summary.txt"
tail -12 "$LOG/web_build.log"
