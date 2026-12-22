#!/usr/bin/env bash
# 归因实验：把 2b-1 的两处接线临时退回原状，证明新测试确实会红（而不是恒等通过）。
# 用法: bash attr_probe.sh [apply|restore]
set -euo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
STORE=app/persistence/execution_infra_store.py
API=app/api/v3/implementation.py
BAK=scratch/tools/attr-backup
PY=/home/aw/.venvs/cda/bin/python

case "${1:-}" in
  apply)
    mkdir -p "$BAK"
    cp -f "$STORE" "$BAK/" ; cp -f "$API" "$BAK/"
    # 1) unified 校验退回 legacy 校验
    sed -i 's/self._db.ensure_unified_schema()/self._db.ensure_schema()/' "$STORE"
    # 2) 端点退回"无视 context，只读内置"
    sed -i 's/return resolve_environments(None if context is None else context.database)/return resolve_environments(None)/' "$API"
    sed -i 's/                None if context is None else context.database,/                None,/' "$API"
    grep -n 'ensure_schema()\|resolve_environments(None)\|^                None,' "$STORE" "$API" | head
    ;;
  restore)
    cp -f "$BAK/execution_infra_store.py" "$STORE"
    cp -f "$BAK/implementation.py" "$API"
    md5sum "$BAK/execution_infra_store.py" "$STORE" "$BAK/implementation.py" "$API"
    ;;
  run)
    "$PY" -m pytest tests/unit/test_execution_infra_store.py -q 2>&1 | tail -12
    ;;
  *)
    echo "usage: $0 apply|run|restore" ; exit 2
    ;;
esac
