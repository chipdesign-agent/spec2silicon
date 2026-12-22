"""双草稿资产的追加迁移。正文为 ArtifactRef；旧 DDL 与 ledger 身份不变。"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import ForeignKey as FK
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

STEP_LAYOUT = TableLayout(
    "platform_schema_steps",
    (C("migration", "varchar(64)"), C("ordinal", "int"), C("migration_checksum", "char(64)"),
     C("statement_checksum", "char(64)"), C("state", "varchar(16)"), C("updated_at", "datetime(6)")),
    (I("PRIMARY", ("migration", "ordinal")),),
)

PROJECT_METADATA = TableLayout(
    "platform_project_metadata",
    (C("tenant_id", "varchar(64)"), C("project_id", "varchar(64)"), C("description", "varchar(2000)"),
     C("status", "varchar(16)"), C("owner_subject", "varchar(191)"), C("version", "bigint"),
     C("checksum", "char(71)"), C("updated_by", "varchar(191)"), C("updated_at", "datetime(6)")),
    (I("PRIMARY", ("tenant_id", "project_id")),),
    (FK("asset_project_parent", ("tenant_id", "project_id"), "platform_projects", ("tenant_id", "project_id")),),
)

DESIGN_METADATA = TableLayout(
    "platform_design_metadata",
    (C("design_id", "char(32)"), C("scope_key", "varchar(191)"), C("description", "varchar(2000)"),
     C("category", "varchar(64)"), C("tags_json", "text"), C("template_source", "varchar(240)", True),
     C("draft_authority", "varchar(16)"), C("version", "bigint"), C("checksum", "char(71)"),
     C("updated_by", "varchar(191)"), C("updated_at", "datetime(6)")),
    (I("PRIMARY", ("design_id",)), I("asset_design_scope", ("scope_key", "design_id"), True)),
    (FK("asset_design_parent", ("design_id",), "platform_designs", ("design_id",)),),
)

_VERSION_COLUMNS = (
    C("scope_key", "varchar(191)"), C("design_id", "char(32)"), C("version", "bigint"),
    C("schema_version", "int"), C("manifest_ref_json", "text"), C("checksum", "char(71)"),
    C("base_revision_id", "char(32)", True), C("created_by", "varchar(191)"), C("created_at", "datetime(6)"),
)
_SOURCE_KEY = ("scope_key", "design_id", "version")
_DESIGN_KEY = ("scope_key", "design_id")

SOURCE_VERSIONS = TableLayout(
    "platform_design_draft_versions", _VERSION_COLUMNS,
    (I("PRIMARY", _SOURCE_KEY), I("asset_source_base", ("base_revision_id",))),
    (FK("asset_source_design", _DESIGN_KEY, DESIGN_METADATA.name, _DESIGN_KEY),
     FK("asset_source_base_revision", ("base_revision_id",), "platform_unified_revisions", ("design_revision_id",))),
)

SOURCE_HEADS = TableLayout(
    "platform_design_draft_heads",
    (C("scope_key", "varchar(191)"), C("design_id", "char(32)"), C("version", "bigint"),
     C("checksum", "char(71)"), C("updated_by", "varchar(191)"), C("updated_at", "datetime(6)")),
    (I("PRIMARY", _DESIGN_KEY), I("asset_source_head_version", _SOURCE_KEY)),
    (FK("asset_source_head", _SOURCE_KEY, SOURCE_VERSIONS.name, _SOURCE_KEY),),
)

STRUCTURE_VERSIONS = TableLayout(
    "platform_structure_versions",
    (*_VERSION_COLUMNS, C("semantic_checksum", "char(71)"), C("presence", "varchar(16)")),
    (I("PRIMARY", _SOURCE_KEY), I("asset_structure_base", ("base_revision_id",))),
    (FK("asset_structure_design", _DESIGN_KEY, DESIGN_METADATA.name, _DESIGN_KEY),
     FK("asset_structure_base_revision", ("base_revision_id",), "platform_unified_revisions", ("design_revision_id",))),
)

STRUCTURE_HEADS = TableLayout(
    "platform_structure_drafts", SOURCE_HEADS.columns,
    (I("PRIMARY", _DESIGN_KEY), I("asset_structure_head_version", _SOURCE_KEY)),
    (FK("asset_structure_head", _SOURCE_KEY, STRUCTURE_VERSIONS.name, _SOURCE_KEY),),
)

REVISION_ATTACHMENTS = TableLayout(
    "platform_revision_attachments",
    (C("design_revision_id", "char(32)"), C("scope_key", "varchar(191)"), C("design_id", "char(32)"),
     C("role", "varchar(32)"), C("path", "varchar(240)"), C("artifact_ref_json", "text"),
     C("checksum", "char(71)"), C("source_version", "bigint"), C("structure_version", "bigint")),
    (I("PRIMARY", ("design_revision_id", "role", "path")),
     I("asset_attachment_source", (*_DESIGN_KEY, "source_version")),
     I("asset_attachment_structure", (*_DESIGN_KEY, "structure_version"))),
    (FK("asset_attachment_revision", ("design_revision_id",), "platform_unified_revisions", ("design_revision_id",)),
     FK("asset_attachment_source", (*_DESIGN_KEY, "source_version"), SOURCE_VERSIONS.name, _SOURCE_KEY),
     FK("asset_attachment_structure", (*_DESIGN_KEY, "structure_version"), STRUCTURE_VERSIONS.name, _SOURCE_KEY)),
)

IDE_OPERATIONS = TableLayout(
    "platform_ide_operations",
    (C("scope_key", "varchar(191)"), C("actor", "varchar(191)"), C("operation", "varchar(64)"),
     C("key_digest", "char(71)"), C("request_checksum", "char(71)"), C("result_json", "text"),
     C("result_checksum", "char(71)"), C("created_at", "datetime(6)")),
    (I("PRIMARY", ("scope_key", "actor", "operation", "key_digest")),),
)

IMPORT_SESSIONS = TableLayout(
    "platform_design_import_sessions",
    (C("scope_key", "varchar(191)"), C("design_id", "char(32)"), C("import_id", "char(32)"),
     C("zip_ref_json", "text"), C("preview_json", "text"), C("preview_checksum", "char(71)"),
     C("created_by", "varchar(191)"), C("created_at", "datetime(6)")),
    (I("PRIMARY", ("scope_key", "design_id", "import_id")), I("asset_import_design", ("design_id",))),
    (FK("asset_import_design", ("design_id",), "platform_designs", ("design_id",)),),
)

GENERATION_SESSIONS = TableLayout(
    "platform_design_generation_sessions",
    (C("scope_key", "varchar(191)"), C("design_id", "char(32)"), C("generation_id", "char(32)"),
     C("preview_json", "text"), C("preview_checksum", "char(71)"),
     C("created_by", "varchar(191)"), C("created_at", "datetime(6)")),
    (I("PRIMARY", ("scope_key", "design_id", "generation_id")), I("asset_generation_design", ("design_id",))),
    (FK("asset_generation_design", ("design_id",), "platform_designs", ("design_id",)),),
)

REGION_PROPOSALS = TableLayout(
    "platform_design_region_proposals",
    (C("scope_key", "varchar(191)"), C("design_id", "char(32)"), C("proposal_id", "char(32)"),
     C("created_by", "varchar(191)"), C("created_at", "datetime(6)"), C("proposal_ref_json", "text")),
    (I("PRIMARY", ("scope_key", "design_id", "proposal_id")),),
    (FK("asset_region_design", _DESIGN_KEY, DESIGN_METADATA.name, _DESIGN_KEY),),
)
REGION_PROPOSAL_MIGRATION = Migration(
    "unified_21_region_proposals", (REGION_PROPOSALS.ddl,), layouts=(REGION_PROPOSALS,),
)

_ASSET_LAYOUTS = (STEP_LAYOUT, PROJECT_METADATA, DESIGN_METADATA, SOURCE_VERSIONS, SOURCE_HEADS)
_STRUCTURE_LAYOUTS = (STRUCTURE_VERSIONS, STRUCTURE_HEADS, REVISION_ATTACHMENTS)
ASSET_MIGRATIONS = (
    Migration("unified_12_asset_metadata", tuple(t.ddl for t in _ASSET_LAYOUTS), layouts=_ASSET_LAYOUTS),
    Migration("unified_13_structure_revision", tuple(t.ddl for t in _STRUCTURE_LAYOUTS), layouts=_STRUCTURE_LAYOUTS),
    Migration("unified_13a_ide_operations", (IDE_OPERATIONS.ddl,), layouts=(IDE_OPERATIONS,)),
    Migration("unified_13b_import_sessions", (IMPORT_SESSIONS.ddl,), layouts=(IMPORT_SESSIONS,)),
    Migration("unified_13c_generation_sessions", (GENERATION_SESSIONS.ddl,), layouts=(GENERATION_SESSIONS,)),
)
