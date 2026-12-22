#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/web || exit 1
echo "=== scripts ==="
sed -n '1,30p' package.json
echo "=== vitest config ==="
ls vite.config.* vitest.config.* 2>/dev/null
grep -n "test:" -A 12 vite.config.ts 2>/dev/null
echo "=== setupFiles ==="
ls src/*.ts src/*.tsx 2>/dev/null | head -20
grep -rn "cleanup" vite.config.ts src/test* 2>/dev/null | head
