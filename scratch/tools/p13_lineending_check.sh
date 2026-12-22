#!/bin/bash
# 核查：本轮改动的文档是否出现 CRLF/LF 混用（避免精确替换写入异种行尾）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
for f in README.md PROGRESS.md docs/config.md docs/security.md docs/deployment.md \
         docs/execution-evidence-audit.md docs/unified-design-to-eda-acceptance.md \
         docs/naming-and-boundaries.md docs/progress.md; do
    total=$(wc -l < "$f")
    crlf=$(grep -cU $'\r$' "$f" 2>/dev/null || echo 0)
    if [ "$crlf" -eq 0 ]; then
        kind="LF-only"
    elif [ "$crlf" -eq "$total" ]; then
        kind="CRLF-only"
    else
        kind="MIXED(crlf=${crlf}/total=${total})"
    fi
    printf '%-48s %s\n' "$f" "$kind"
done
