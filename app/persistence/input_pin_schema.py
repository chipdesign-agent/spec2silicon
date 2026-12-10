"""Run 完整固定输入的追加迁移（unified_16）。

一个 Run 一旦创建，它到底用了哪些输入就必须**永久可读**：Revision 快照、受管工作流
版本、Plan 的 schema 2 完整输入镜像（workflow/profile 版本、交付后端、测试资产、配方、
预算）以及批准资源。这些都落在 ``platform_run_input_pins``，与 Run 行同事务写入，
后续 Plan 编辑或 Profile 改版都不回写这里（红线 6：失败版本保留、不覆盖历史）。

约定与 :mod:`app.persistence.workflow_schema` 一致：声明式 ``TableLayout``、外键显式
前缀索引、列类型限定、形状漂移 fail-closed。

边界：

* **不复制真相**：Revision、Plan 版本、工作流版本、Profile 版本行仍是各自表的权威，
  本表只存 Run 视角的冻结投影与摘要；
* 历史 Run（unified_16 之前创建）没有本表行，读回为「未固定」，不做补写、不猜测；
* ``source='unbound'`` 表示该 Run 未绑定 Task/Plan（兼容入口/回归派发），此时
  Plan 侧字段必须为空，缺哪些维度由 ``reason_json`` 明确列出，绝不伪造；
* 摘要列全部为 ``char(71)``（``sha256:<64hex>``），与既有 ``_DIGEST`` 口径一致；
* 外键指向 unified_14/15 已建表，本迁移排在最后，不引入尚未存在的目标。
"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import ForeignKey as FK
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

_STABLE = "char(32)"
_ACTOR = "varchar(191)"
_DIGEST = "char(71)"

RUN_INPUT_PINS = TableLayout(
    "platform_run_input_pins",
    (
        C("run_id", _STABLE),
        C("scope_key", "varchar(191)"),
        C("design_id", _STABLE),
        C("revision_id", _STABLE),
        C("snapshot_hash", _DIGEST),
        C("source", "varchar(16)"),
        C("task_id", _STABLE, True),
        C("plan_version_id", _STABLE, True),
        C("plan_version", "int", True),
        C("plan_checksum", _DIGEST, True),
        C("workflow_version_id", _STABLE, True),
        C("simulator_profile_version_id", _STABLE, True),
        C("provider_digest", _DIGEST),
        C("assets_digest", _DIGEST, True),
        C("expected_tests", "int", True),
        C("pin_sha256", _DIGEST),
        C("payload_json", "mediumtext"),
        C("reason_json", "text"),
        C("pinned_by", _ACTOR),
        C("pinned_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("run_id",)),
        I("run_input_pin_scope", ("scope_key", "run_id"), True),
        I("run_input_pin_design", ("scope_key", "design_id", "revision_id", "run_id")),
        # 每条外键都要有以该列为最左前缀的显式索引：否则 InnoDB 自己补一个隐式索引，
        # ``verify()`` 的索引全等比较当场落不平等（与 workflow_schema 同一口径）。
        # run_id 复用主键，不需要额外声明。
        I("run_input_pin_plan", ("plan_version_id",)),
        I("run_input_pin_revision", ("revision_id",)),
        I("run_input_pin_workflow", ("workflow_version_id",)),
        I("run_input_pin_profile", ("simulator_profile_version_id",)),
        I("run_input_pin_task", ("scope_key", "task_id", "run_id")),
        I("run_input_pin_digest", ("pin_sha256",)),
    ),
    (
        FK("run_input_pin_run", ("run_id",), "platform_unified_runs", ("run_id",)),
        FK("run_input_pin_revision", ("revision_id",), "platform_unified_revisions",
           ("design_revision_id",)),
        FK("run_input_pin_plan", ("plan_version_id",), "platform_verification_plan_versions",
           ("plan_version_id",)),
        FK("run_input_pin_workflow", ("workflow_version_id",), "platform_verification_workflow_versions",
           ("workflow_version_id",)),
        FK("run_input_pin_profile", ("simulator_profile_version_id",), "platform_simulator_profile_versions",
           ("profile_version_id",)),
    ),
)

PIN_MIGRATIONS = (
    Migration("unified_16_run_input_pins", (RUN_INPUT_PINS.ddl,), layouts=(RUN_INPUT_PINS,)),
)

__all__ = ["PIN_MIGRATIONS", "RUN_INPUT_PINS"]
