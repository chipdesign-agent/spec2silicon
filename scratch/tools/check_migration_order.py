"""只读检查：统一迁移链的声明式顺序 + 新模块 import 冒烟 + DDL 形状。"""
import app.persistence.execution_infra_schema as infra
import app.persistence.orfs_run_schema as orfs_schema
from app.persistence.orfs_run_store import OrfsRunStore  # noqa: F401  (import 冒烟)
from app.persistence.unified_schema import UNIFIED_MIGRATIONS

first = next(i for i, m in enumerate(UNIFIED_MIGRATIONS) if m.layouts)
bad = [m.name for m in UNIFIED_MIGRATIONS[first:] if not m.layouts]
print("total:", len(UNIFIED_MIGRATIONS))
print("first_layout_index:", first, UNIFIED_MIGRATIONS[first].name)
print("raw_ddl_after_declared:", bad)
for migration in (*infra.EXECUTION_INFRA_MIGRATIONS, *orfs_schema.ORFS_RUN_MIGRATIONS):
    assert migration.statements == tuple(layout.ddl for layout in migration.layouts)
    print(migration.name, "->", migration.tables, "checksum", migration.checksum[:12])
