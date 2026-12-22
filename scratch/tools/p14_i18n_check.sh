#!/usr/bin/env bash
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
echo "=== i18n diff stat ==="
git diff --stat -- web/src/i18n/I18nContext.tsx
echo "=== dup phys keys (should be empty) ==="
grep -o '"phys\.[a-zA-Z.]*"' web/src/i18n/I18nContext.tsx | sort | uniq -d
echo "=== phys key count ==="
grep -o '"phys\.[a-zA-Z.]*"' web/src/i18n/I18nContext.tsx | sort -u | wc -l
echo "=== working tree stat ==="
git status --porcelain | head -30
