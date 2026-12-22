#!/usr/bin/env bash
# P14 记账前取证：测试文件改动范围、i18n 新键计数、untracked 前端文件。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== test-file diffstat ==="
git diff --stat -- 'web/src/**/*.test.ts' 'web/src/**/*.test.tsx' web/src/test | tail -12
echo "=== new i18n keys by prefix ==="
git diff -- web/src/i18n/I18nContext.tsx | grep -E '^\+\s+"' | sed -E 's/^\+\s*"([^"]+)".*/\1/' \
  | awk -F. '{print $1}' | sort | uniq -c | sort -rn
echo "=== untracked web files ==="
git ls-files --others --exclude-standard -- web/src | sed 's/^/  /'
echo "=== workbench.ts lines ==="
wc -l web/src/lib/workbench.ts web/src/lib/workbench.test.ts web/src/api/implementation.ts \
  web/src/components/workbench/WorkbenchDrawer.tsx web/src/components/orfs/PhysicalDesignView.tsx
