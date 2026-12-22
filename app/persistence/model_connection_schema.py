"""个人模型连接、默认指针与调用账本的追加式布局。"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import ForeignKey as FK
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

OWNER = ("tenant_id", "owner_subject")
KEY = (*OWNER, "connection_id")
OWNER_COLUMNS = (C("tenant_id", "varchar(64)"), C("owner_subject", "varchar(128)"))

MODEL_CONNECTIONS = TableLayout(
    "platform_model_connections",
    (*OWNER_COLUMNS, C("connection_id", "char(32)"), C("display_name", "varchar(120)"),
     C("target_id", "varchar(64)"), C("protocol", "varchar(32)"), C("model", "varchar(200)"),
     C("secret_token", "text", True), C("target_digest", "char(64)"), C("revision", "bigint"),
     C("state", "varchar(16)"), C("verified_digest", "char(64)", True),
     C("verified_at", "datetime(6)", True), C("updated_at", "datetime(6)")),
    (I("PRIMARY", KEY),),
)
MODEL_DEFAULTS = TableLayout(
    "platform_model_connection_defaults",
    (*OWNER_COLUMNS, C("connection_id", "char(32)", True)),
    (I("PRIMARY", OWNER), I("model_default_binding", KEY)),
    (FK("model_default_owner_fk", KEY, MODEL_CONNECTIONS.name, KEY),),
)
MODEL_ORGANIZATION = TableLayout(
    "platform_model_organization",
    (C("tenant_id", "varchar(64)"), C("provider_id", "varchar(64)"), C("target_id", "varchar(64)"),
     C("target_digest", "char(64)"), C("protocol", "varchar(32)"), C("revision", "bigint"),
     C("binding_id", "char(32)"), C("verified_at", "datetime(6)", True)),
    (I("PRIMARY", ("tenant_id", "provider_id")),),
)
MODEL_LIMITS = TableLayout(
    "platform_model_limits",
    (C("bucket_id", "varchar(128)"), C("window_id", "bigint"), C("reserved", "int")),
    (I("PRIMARY", ("bucket_id",)),),
)
MODEL_LEASES = TableLayout(
    "platform_model_leases",
    (C("lease_id", "char(32)"), C("expires_at", "datetime(6)")),
    (I("PRIMARY", ("lease_id",)), I("model_lease_expiry", ("expires_at",))),
)
MODEL_DELEGATIONS = TableLayout(
    "platform_model_delegations",
    (C("task_kind", "varchar(32)"), C("task_id", "varchar(128)"), C("scope_key", "varchar(191)"),
     C("delegation_json", "text")),
    (I("PRIMARY", ("task_kind", "task_id", "scope_key")),),
)
MODEL_LAYOUTS = (MODEL_CONNECTIONS, MODEL_DEFAULTS, MODEL_ORGANIZATION, MODEL_LIMITS, MODEL_LEASES, MODEL_DELEGATIONS)
MODEL_MIGRATIONS = (
    Migration("enterprise_model_connections_01", tuple(item.ddl for item in MODEL_LAYOUTS), layouts=MODEL_LAYOUTS),
)
