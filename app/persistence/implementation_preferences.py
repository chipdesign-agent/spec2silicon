"""Project defaults for physical implementation, independent of RTL revisions."""
from __future__ import annotations

from typing import Any

from app.persistence.schema import Migration
from app.persistence.table_layout import Column, ForeignKey, Index, TableLayout
from app.security.scope import ResourceScope

LAYOUT = TableLayout(
    "platform_project_implementation_defaults",
    (
        Column("tenant_id", "varchar(24)"),
        Column("project_id", "varchar(24)"),
        Column("flow_id", "varchar(64)"),
    ),
    (Index("PRIMARY", ("tenant_id", "project_id")),),
    (
        ForeignKey(
            "implementation_defaults_project", ("tenant_id", "project_id"),
            "platform_projects", ("tenant_id", "project_id"),
        ),
    ),
)
MIGRATION = Migration("unified_23_implementation_defaults", (LAYOUT.ddl,), layouts=(LAYOUT,))


def project_default(db: Any, scope: ResourceScope) -> str | None:
    with db.connection() as conn:
        row = db.fetch_one(
            conn, f"SELECT flow_id FROM {LAYOUT.name} WHERE tenant_id=%s AND project_id=%s",
            (scope.tenant, scope.project),
        )
    return None if row is None else str(row["flow_id"])


def insert_project_default(db: Any, conn: Any, scope: ResourceScope, flow_id: str) -> None:
    db.execute(
        conn, f"INSERT INTO {LAYOUT.name} (tenant_id,project_id,flow_id) VALUES (%s,%s,%s)",
        (scope.tenant, scope.project, flow_id),
    )
