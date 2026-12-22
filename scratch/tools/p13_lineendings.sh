#!/bin/bash
# 取证：待更正文档的行尾类型，避免 LF 片段匹配 CRLF 源码导致精确替换恒定失败。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
for f in README.md docs/config.md docs/execution-evidence-audit.md \
         docs/unified-design-to-eda-acceptance.md docs/naming-and-boundaries.md \
         docs/deployment.md docs/security.md docs/progress.md PROGRESS.md BLOCKERS.md; do
    if grep -qU $'\r' "$f" 2>/dev/null; then
        kind=CRLF
    else
        kind=LF
    fi
    printf '%-48s %s\n' "$f" "$kind"
done
