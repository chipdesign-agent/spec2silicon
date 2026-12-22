#!/usr/bin/env bash
# 只对 P10-g 改动文件跑 ruff（跳过全量单测，快速复核 import 排序）。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
RUFF=""
for candidate in $(find /home/aw/.cache/uv -type f -name ruff -perm -u+x 2>/dev/null); do
    version=$("$candidate" --version 2>/dev/null)
    case "$version" in
        *0.17.6*) RUFF="$candidate" ;;
    esac
done
if [ -z "$RUFF" ]; then
    echo "RUFF_0.17.6_NOT_AVAILABLE_LOCALLY"
    exit 3
fi
echo "using $RUFF"
"$RUFF" check app/sandbox/reclaim.py scripts/reclaim_containers.py \
    tests/unit/test_sandbox_reclaim.py scratch/tools/serve_unified_isolated.py
echo "ruff_rc=$?"
"$RUFF" check app tests 2>&1 | tail -3
echo "ruff_suite_rc=$?"
