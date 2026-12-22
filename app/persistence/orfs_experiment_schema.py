"""Durable strategy versions, per-cohort head, and bounded paired experiments."""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

POLICIES = TableLayout(
    name="platform_orfs_policy_versions",
    columns=(C("policy_id", "char(64)"), C("scope_key", "varchar(191)"),
             C("document_json", "text")),
    indexes=(I("PRIMARY", ("scope_key", "policy_id")),),
)
HEADS = TableLayout(
    name="platform_orfs_policy_heads",
    columns=(C("scope_key", "varchar(191)"), C("cohort_id", "char(64)"),
             C("policy_id", "char(64)"), C("active_experiment_id", "char(32)", nullable=True)),
    indexes=(I("PRIMARY", ("scope_key", "cohort_id")),),
)
EXPERIMENTS = TableLayout(
    name="platform_orfs_policy_experiments",
    columns=(C("experiment_id", "char(32)"), C("scope_key", "varchar(191)"),
             C("cohort_id", "char(64)"), C("state", "varchar(16)"),
             C("plan_json", "mediumtext"), C("decision_json", "text", nullable=True),
             C("created_at", "datetime(6)")),
    indexes=(I("PRIMARY", ("experiment_id",)),
             I("orfs_experiment_cohort", ("scope_key", "cohort_id")),
             I("orfs_experiment_active", ("state", "created_at", "experiment_id"))),
)
ORFS_EXPERIMENT_MIGRATIONS = (
    Migration("unified_19_orfs_policy_experiments", tuple(
        item.ddl for item in (POLICIES, HEADS, EXPERIMENTS)
    ), layouts=(POLICIES, HEADS, EXPERIMENTS)),
)
