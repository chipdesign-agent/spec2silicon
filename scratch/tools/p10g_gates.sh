#!/usr/bin/env bash
# 改动 reclaim 归属判定后的门禁：全量单测 + ruff 0.17.6（本地 uv 缓存可执行文件）。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
PY=/home/aw/.venvs/cda/bin/python
echo "=== pytest tests/unit ==="
"$PY" -m pytest tests/unit -q 2>&1 | tail -4
echo "pytest_rc=${PIPESTATUS[0]}"
echo "=== ruff ==="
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
"$RUFF" check app tests 2>&1 | tail -6
echo "ruff_rc=${PIPESTATUS[0]}"
echo "=== 本轮改动文件单独查 ==="
"$RUFF" check app/sandbox/reclaim.py scripts/reclaim_containers.py \
    tests/unit/test_sandbox_reclaim.py scratch/tools/serve_unified_isolated.py 2>&1 | tail -12
echo "ruff_files_rc=${PIPESTATUS[0]}"
