"""项目空间创建回执的追加式迁移；不改动既有迁移摘要。"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

PROVISION_LAYOUT = TableLayout(
    "platform_space_receipts",
    (
        C("tenant_id", "varchar(24)"),
        C("actor", "varchar(128)"),
        C("key_hash", "char(64)"),
        C("payload_digest", "char(64)"),
        C("response_json", "mediumtext"),
        C("created_at", "datetime(6)"),
    ),
    (I("PRIMARY", ("tenant_id", "actor", "key_hash")),),
)
PROVISION_MIGRATIONS = (
    Migration("access_settings_01_space_receipts", (PROVISION_LAYOUT.ddl,), layouts=(PROVISION_LAYOUT,)),
)
