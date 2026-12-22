#!/usr/bin/env bash
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
/home/aw/.venvs/cda/bin/python - <<'PY'
from app.persistence import platform_db as pdb
from app.persistence import unified_schema as us

names = lambda seq: [getattr(m, "name", "?") for m in seq]
for label, seq in (
    ("platform_db.PLATFORM_MIGRATIONS", getattr(pdb, "PLATFORM_MIGRATIONS", None)),
    ("unified_schema.UNIFIED_MIGRATIONS", getattr(us, "UNIFIED_MIGRATIONS", None)),
    ("unified_schema.PLATFORM_MIGRATIONS", getattr(us, "PLATFORM_MIGRATIONS", None)),
):
    if seq is None:
        print(f"{label}: <不存在>")
        continue
    ns = names(seq)
    print(f"{label}: 条数={len(ns)} 含 exec_infra_01_environments={'exec_infra_01_environments' in ns}")

# 建表声明归属
from app.persistence.execution_infra_schema import EXECUTION_INFRA_MIGRATIONS
print("EXECUTION_INFRA_MIGRATIONS 条数=", len(EXECUTION_INFRA_MIGRATIONS),
      "名字=", names(EXECUTION_INFRA_MIGRATIONS))
PY
