"""企业身份的追加式 schema；不改写历史基础表或工程 owner。"""

from app.persistence.schema import Migration
from app.persistence.asset_schema import STEP_LAYOUT
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

# 结构化正文使用带摘要的 mediumtext；键和查询索引保持显式且长度受限。
IDENTITY_TABLES = {
    "users": "platform_identity_users",
    "external": "platform_oidc_identities",
    "policy": "platform_instance_auth",
    "versions": "platform_oidc_config_versions",
    "operations": "platform_auth_operations",
    "sessions": "platform_auth_session_context",
    "attempts": "platform_auth_attempt_context",
    "limits": "platform_auth_rate_limits",
    "events": "platform_auth_events",
    "tokens": "platform_auth_token_context",
    "executions": "platform_auth_execution_context",
}

IDENTITY_LAYOUTS = tuple(
    TableLayout(
        name,
        (
            C("record_id", "varchar(128)"),
            C("lookup_key", "char(64)", True),
            C("document_json", "mediumtext"),
            C("document_checksum", "char(64)"),
            C("updated_at", "datetime(6)"),
        ),
        (I("PRIMARY", ("record_id",)), I("identity_lookup", ("lookup_key",), unique=kind == "users")),
    )
    for kind, name in IDENTITY_TABLES.items()
)
IDENTITY_STEP_LAYOUT = TableLayout("platform_identity_schema_steps", STEP_LAYOUT.columns, STEP_LAYOUT.indexes)
IDENTITY_MIGRATIONS = (
    Migration("enterprise_identity_01", tuple(t.ddl for t in (IDENTITY_STEP_LAYOUT, *IDENTITY_LAYOUTS)),
              layouts=(IDENTITY_STEP_LAYOUT, *IDENTITY_LAYOUTS)),
)
