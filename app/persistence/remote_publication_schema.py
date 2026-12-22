"""Append-only schema evolution for remote simulation publication identity."""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

_STAGE_PUBLICATIONS_BEFORE = TableLayout(
    name="platform_unified_stage_publications",
    columns=(
        C("attempt_id", "char(32)"),
        C("scope_key", "varchar(191)"),
        C("run_id", "char(32)"),
        C("stage_id", "varchar(64)"),
        C("job_id", "char(32)"),
        C("fencing_token", "bigint"),
        C("session_id", "char(32)"),
        C("snapshot_hash", "char(71)"),
        C("container_execution_id", "char(32)"),
        C("publication_json", "mediumtext"),
        C("published_at", "datetime(6)"),
    ),
    indexes=(
        I("PRIMARY", ("attempt_id",)),
        I("unified_stage_publication_fence", ("job_id", "fencing_token"), unique=True),
        I("unified_stage_publication_container", ("container_execution_id",), unique=True),
        I("unified_stage_publication_run", ("scope_key", "run_id", "stage_id")),
    ),
)

_STAGE_PUBLICATIONS = TableLayout(
    name="platform_unified_stage_publications",
    columns=(
        C("attempt_id", "char(32)"),
        C("scope_key", "varchar(191)"),
        C("run_id", "char(32)"),
        C("stage_id", "varchar(64)"),
        C("job_id", "char(32)"),
        C("fencing_token", "bigint"),
        C("session_id", "char(32)"),
        C("snapshot_hash", "char(71)"),
        C("container_execution_id", "char(32)", nullable=True),
        C("remote_execution_id", "char(32)", nullable=True),
        C("publication_json", "mediumtext"),
        C("published_at", "datetime(6)"),
    ),
    indexes=(
        I("PRIMARY", ("attempt_id",)),
        I("unified_stage_publication_fence", ("job_id", "fencing_token"), unique=True),
        I("unified_stage_publication_container", ("container_execution_id",), unique=True),
        I("unified_stage_publication_remote", ("remote_execution_id",), unique=True),
        I("unified_stage_publication_run", ("scope_key", "run_id", "stage_id")),
    ),
)

REMOTE_PUBLICATION_MIGRATIONS = (
    Migration(
        "unified_20_remote_publication_identity",
        (
            """
            ALTER TABLE platform_unified_stage_publications
                MODIFY COLUMN container_execution_id CHAR(32) NULL,
                ADD COLUMN remote_execution_id CHAR(32) NULL AFTER container_execution_id,
                ADD UNIQUE KEY unified_stage_publication_remote (remote_execution_id)
            """,
        ),
        layouts=(_STAGE_PUBLICATIONS,),
        preconditions=(_STAGE_PUBLICATIONS_BEFORE,),
    ),
)

