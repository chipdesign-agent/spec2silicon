"""物理优化会话追加迁移；不改变既有实验或执行表。"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import ForeignKey as FK
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout as T

SESSIONS = T(
    "platform_physical_optimization_sessions",
    (
        C("session_id", "char(32)"),
        C("scope_key", "varchar(191)"),
        C("design_id", "char(32)"),
        C("actor", "varchar(191)"),
        C("request_key", "char(64)"),
        C("request_checksum", "char(71)"),
        C("state", "varchar(32)"),
        C("state_json", "mediumtext"),
        C("checksum", "char(71)"),
        C("updated_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("session_id",)),
        I("po_scope_session", ("scope_key", "session_id"), unique=True),
        I("po_request", ("scope_key", "actor", "request_key"), unique=True),
        I("po_active", ("state", "updated_at", "session_id")),
        I("po_design", ("scope_key", "design_id", "updated_at", "session_id")),
    ),
)


def child(name: str, columns: tuple, indexes: tuple) -> T:
    return T(
        name,
        (C("scope_key", "varchar(191)"), C("session_id", "char(32)"), *columns),
        indexes,
        (
            FK(
                "po_" + name.removeprefix("platform_physical_optimization_") + "_session",
                ("scope_key", "session_id"),
                SESSIONS.name,
                ("scope_key", "session_id"),
            ),
        ),
    )


PLANS = child(
    "platform_physical_optimization_plans",
    (C("version", "int"), C("plan_json", "mediumtext"), C("checksum", "char(71)")),
    (I("PRIMARY", ("scope_key", "session_id", "version")),),
)
MESSAGES = child(
    "platform_physical_optimization_messages",
    (C("seq", "bigint"), C("role", "varchar(16)"), C("text", "text"), C("created_at", "datetime(6)")),
    (I("PRIMARY", ("scope_key", "session_id", "seq")),),
)
TRIALS = child(
    "platform_physical_optimization_trials",
    (C("trial_id", "char(32)"), C("plan_version", "int"), C("state_json", "mediumtext"), C("checksum", "char(71)")),
    (I("PRIMARY", ("scope_key", "session_id", "trial_id")),),
)
EVENTS = child(
    "platform_physical_optimization_events",
    (C("seq", "bigint"), C("kind", "varchar(32)"), C("payload_json", "text"), C("created_at", "datetime(6)")),
    (I("PRIMARY", ("scope_key", "session_id", "seq")),),
)
LAYOUTS = (SESSIONS, PLANS, MESSAGES, TRIALS, EVENTS)
PHYSICAL_OPTIMIZATION_MIGRATIONS = (
    Migration("unified_22_physical_optimization", tuple(layout.ddl for layout in LAYOUTS), layouts=LAYOUTS),
)
