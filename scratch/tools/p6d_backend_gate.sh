#!/usr/bin/env bash
# P6-d 后端门禁：lint → 严格单元/集成 → 真实 MySQL/MinIO 存储集成。
# 每阶段打印真实命令、退出码与耗时，便于直接抄进 PROGRESS.md。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2
PY=/home/aw/.venvs/cda/bin/python
RUFF=/home/aw/.local/bin/uv
LOG=scratch/p6d-gate

echo "== stage: lint ==" | tee "$LOG-lint.log"
"$RUFF" tool run --offline ruff check app tests 2>&1 | tail -n 5 | tee -a "$LOG-lint.log"
echo "lint exit=${PIPESTATUS[0]}"

echo "== stage: strict (pytest tests -q -W error) ==" | tee "$LOG-strict.log"
start=$SECONDS
CDA_STRICT_CI=1 "$PY" -m pytest tests -q -W error -p no:cacheprovider 2>&1 | tail -n 25 | tee "$LOG-strict.log"
echo "strict exit=${PIPESTATUS[0]} elapsed=$((SECONDS - start))s"

echo "== stage: storage-it (real MySQL/MinIO) ==" | tee "$LOG-storage.log"
start=$SECONDS
CDA_STRICT_CI=1 CDA_STORAGE_IT=1 "$PY" -m pytest \
  tests/integration/test_storage_docker.py \
  tests/integration/test_run_store_mysql.py \
  tests/integration/test_storage_isolation.py \
  tests/integration/test_orfs_run_store_mysql.py \
  -q -p no:cacheprovider 2>&1 | tail -n 25 | tee "$LOG-storage.log"
echo "storage exit=${PIPESTATUS[0]} elapsed=$((SECONDS - start))s"
