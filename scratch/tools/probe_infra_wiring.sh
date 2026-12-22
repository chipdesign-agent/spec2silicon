#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
PY=/home/aw/.venvs/cda/bin/python

echo '=== X1. execution_infra_schema 是否接入迁移列表 ==='
grep -rn 'execution_infra_schema\|INFRA_MIGRATIONS' --include='*.py' app | head -20

echo
echo '=== X2. 该表是否在 UNIFIED_MIGRATIONS 里（运行时真相） ==='
PYTHONPATH=. $PY - <<'PYEOF'
import importlib
mod = importlib.import_module("app.persistence.platform_db")
names = [n for n in dir(mod) if "MIGRATION" in n]
print("platform_db 中的迁移集合:", names)
for n in names:
    seq = getattr(mod, n)
    try:
        ids = [m.name for m in seq]
    except Exception:
        continue
    if any("infra" in i or "environment" in i for i in ids):
        print(f"  {n} 含 infra 迁移:", [i for i in ids if "infra" in i or "environment" in i])
print("总迁移数(UNIFIED 若存在):", len(getattr(mod, "UNIFIED_MIGRATIONS", [])))
PYEOF

echo
echo '=== X3. execution_infra_schema.py 公开的迁移对象名 ==='
grep -n '^INFRA\|^MIGRATION\|Migration(\|name=\|def \|^_\|^[A-Z_]* =' app/persistence/execution_infra_schema.py | head -25

echo
echo '=== X4. sandbox/environment.py 注册表现状 ==='
grep -n 'def get_environment_registry\|_registry\|def create_builtin_environments\|class EnvironmentRegistry' app/sandbox/environment.py | head -20
