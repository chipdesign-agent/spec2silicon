"""Task 工作流与完整 Plan 的追加迁移（unified_14）。

沿用 :mod:`app.persistence.table_layout` 的声明式布局：外键必须显式声明前缀索引，
列类型限定在批准集合内，任何形状漂移在 ``verify()`` 里 fail-closed，绝不自动修表。

不复制既有真相：

* Task 主体与 Plan 版本行继续用 ``platform_verification_tasks`` /
  ``platform_verification_plan_versions``，本模块只加旁表；
* ``platform_verification_task_bindings`` 固定 Task 的默认 Revision 与默认指针，
  旧 Plan 行与其 checksum 保持不变；
* 草稿头与草稿版本分离，与结构草稿（``platform_structure_drafts`` /
  ``platform_structure_versions``）同构，保证编辑历史可重放、head 只做 CAS；
* ``simulator_profile_id`` 只建索引不建外键：指向表在 unified_15 创建，
  DDL 隐式提交下不能反向依赖尚未存在的表，存在性由服务层在事务内复核。
"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import ForeignKey as FK
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

_SCOPE = C("scope_key", "varchar(191)")
_DESIGN = C("design_id", "char(32)")
_TASK = C("task_id", "char(32)")
_STABLE = "char(32)"
_ACTOR = "varchar(191)"
_DIGEST = "char(71)"

TASK_BINDINGS = TableLayout(
    "platform_verification_task_bindings",
    (
        C("task_id", _STABLE), _SCOPE, _DESIGN,
        C("revision_id", _STABLE, True),
        C("plan_version_id", _STABLE, True),
        C("workflow_version_id", _STABLE, True),
        C("simulator_profile_id", _STABLE, True),
        C("binding_version", "bigint"),
        C("checksum", _DIGEST),
        C("updated_by", _ACTOR), C("updated_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("task_id",)),
        I("task_binding_design", ("design_id", "task_id")),
        I("task_binding_scope", ("scope_key", "design_id", "task_id")),
        I("task_binding_revision", ("revision_id",)),
        I("task_binding_plan", ("plan_version_id",)),
        I("task_binding_workflow", ("workflow_version_id",)),
        I("task_binding_profile", ("simulator_profile_id",)),
    ),
    (
        FK("task_binding_task", ("task_id",), "platform_verification_tasks", ("task_id",)),
        FK("task_binding_design", ("design_id",), "platform_designs", ("design_id",)),
        FK("task_binding_revision", ("revision_id",), "platform_unified_revisions", ("design_revision_id",)),
        FK("task_binding_plan", ("plan_version_id",), "platform_verification_plan_versions",
           ("plan_version_id",)),
    ),
)

WORKFLOW_DRAFT_VERSIONS = TableLayout(
    "platform_verification_workflow_draft_versions",
    (
        _SCOPE, _TASK, _DESIGN,
        C("version", "bigint"),
        C("schema_version", "int"),
        C("graph_json", "mediumtext"),
        C("checksum", _DIGEST),
        C("base_version", "bigint"),
        C("message", "varchar(500)"),
        C("created_by", _ACTOR), C("created_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("scope_key", "task_id", "version")),
        I("workflow_draftv_task", ("task_id",)),
        I("workflow_draftv_design", ("scope_key", "design_id", "task_id", "version")),
        I("workflow_draftv_content", ("task_id", "checksum"), True),
    ),
    (FK("workflow_draftv_task", ("task_id",), "platform_verification_tasks", ("task_id",)),),
)

WORKFLOW_DRAFTS = TableLayout(
    "platform_verification_workflow_drafts",
    (
        _SCOPE, _TASK, _DESIGN,
        C("version", "bigint"),
        C("schema_version", "int"),
        C("graph_json", "mediumtext"),
        C("checksum", _DIGEST),
        C("updated_by", _ACTOR), C("updated_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("scope_key", "task_id")),
        I("workflow_draft_task", ("task_id",)),
        I("workflow_draft_head", ("scope_key", "task_id", "version")),
        I("workflow_draft_design", ("scope_key", "design_id", "task_id")),
    ),
    (
        FK("workflow_draft_task", ("task_id",), "platform_verification_tasks", ("task_id",)),
        FK("workflow_draft_head", ("scope_key", "task_id", "version"),
           WORKFLOW_DRAFT_VERSIONS.name, ("scope_key", "task_id", "version")),
    ),
)

WORKFLOW_VERSIONS = TableLayout(
    "platform_verification_workflow_versions",
    (
        C("workflow_version_id", _STABLE), _SCOPE, _DESIGN, _TASK,
        C("version", "int"),
        C("schema_version", "int"),
        C("graph_json", "mediumtext"),
        C("dag_json", "mediumtext"),
        C("checksum", _DIGEST),
        C("dag_checksum", _DIGEST),
        C("compiler_version", "int"),
        C("message", "varchar(500)"),
        C("created_by", _ACTOR), C("created_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("workflow_version_id",)),
        I("workflow_version_task", ("task_id",)),
        I("workflow_version_number", ("task_id", "version"), True),
        I("workflow_version_content", ("task_id", "checksum"), True),
        I("workflow_version_scope", ("scope_key", "design_id", "task_id", "version")),
    ),
    (FK("workflow_version_task", ("task_id",), "platform_verification_tasks", ("task_id",)),),
)

PLAN_BINDINGS = TableLayout(
    "platform_verification_plan_bindings",
    (
        C("plan_binding_id", _STABLE), _SCOPE, _DESIGN, _TASK,
        C("plan_version_id", _STABLE),
        C("revision_id", _STABLE),
        C("workflow_version_id", _STABLE, True),
        C("simulator_profile_version_id", _STABLE, True),
        C("spec_json", "mediumtext"),
        C("checksum", _DIGEST),
        C("created_by", _ACTOR), C("created_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("plan_binding_id",)),
        I("plan_binding_plan", ("plan_version_id",), True),
        I("plan_binding_task", ("scope_key", "design_id", "task_id", "plan_version_id")),
        I("plan_binding_revision", ("revision_id",)),
        I("plan_binding_workflow", ("workflow_version_id",)),
        I("plan_binding_profile", ("simulator_profile_version_id",)),
    ),
    (
        FK("plan_binding_plan", ("plan_version_id",), "platform_verification_plan_versions",
           ("plan_version_id",)),
        FK("plan_binding_revision", ("revision_id",), "platform_unified_revisions", ("design_revision_id",)),
        FK("plan_binding_workflow", ("workflow_version_id",), WORKFLOW_VERSIONS.name,
           ("workflow_version_id",)),
    ),
)

_LAYOUTS = (
    TASK_BINDINGS,
    WORKFLOW_DRAFT_VERSIONS,
    WORKFLOW_DRAFTS,
    WORKFLOW_VERSIONS,
    PLAN_BINDINGS,
)

WORKFLOW_MIGRATIONS = (
    Migration("unified_14_task_workflow", tuple(t.ddl for t in _LAYOUTS), layouts=_LAYOUTS),
)

__all__ = [
    "PLAN_BINDINGS",
    "TASK_BINDINGS",
    "WORKFLOW_DRAFTS",
    "WORKFLOW_DRAFT_VERSIONS",
    "WORKFLOW_MIGRATIONS",
    "WORKFLOW_VERSIONS",
]
