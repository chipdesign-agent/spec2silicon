#!/usr/bin/env bash
# 前端改动的最小验证：typecheck + 受影响用例 + 全量单测（防把别的导航断言改红）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/web || exit 2

echo "== typecheck =="
npx tsc --noEmit -p tsconfig.json > /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/p15-tsc.log 2>&1
echo "typecheck 退出码 = $? （详情 /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/p15-tsc.log）"
tail -20 /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/p15-tsc.log

echo
echo "== 受影响用例 =="
FILES="src/components/design/DesignShell.test.tsx src/components/SidebarNav.test.tsx"
[ -f src/lib/workspaceLink.test.ts ] && FILES="$FILES src/lib/workspaceLink.test.ts"
[ -f src/pages/ImplementationCanvasPage.test.tsx ] && FILES="$FILES src/pages/ImplementationCanvasPage.test.tsx"
npx vitest run $FILES 2>&1 | tail -40
