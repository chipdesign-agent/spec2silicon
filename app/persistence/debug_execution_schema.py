"""P5c 追加执行账本；不改 unified_17 及此前任何迁移的摘要。"""
from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import ForeignKey as FK
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

DEBUG_EXECUTIONS = TableLayout(
    "platform_debug_executions",
    (
        C("run_id", "char(32)"), C("scope_key", "varchar(191)"),
        C("status", "varchar(16)"), C("fence", "bigint"),
        C("lease_until", "datetime(6)", True), C("state_json", "mediumtext"),
        C("state_checksum", "char(71)"), C("updated_at", "datetime(6)"),
    ),
    (I("PRIMARY", ("run_id",)), I("debug_scope", ("scope_key", "status", "updated_at"))),
    (FK("debug_parent_run", ("run_id",), "platform_unified_runs", ("run_id",)),),
)
DEBUG_EXECUTION_MIGRATIONS = (
    Migration("unified_17b_debug_execution", (DEBUG_EXECUTIONS.ddl,), layouts=(DEBUG_EXECUTIONS,)),
)
