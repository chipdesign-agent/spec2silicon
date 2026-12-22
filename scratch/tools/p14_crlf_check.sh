#!/usr/bin/env bash
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
echo "=== line endings: HEAD vs worktree ==="
for f in web/src/i18n/I18nContext.tsx web/src/api/orfs.ts web/src/styles.css; do
  head_crlf=$(git show HEAD:"$f" | grep -c $'\r' || true)
  wt_crlf=$(grep -c $'\r' "$f" || true)
  echo "$f  HEAD_CR=$head_crlf  WORKTREE_CR=$wt_crlf"
done
ls .gitattributes 2>/dev/null || echo "no .gitattributes"
