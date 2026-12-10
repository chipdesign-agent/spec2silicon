"""ORFS 实现运行索引的追加迁移（unified_18）。

Phase 12 的 ORFS flow 一次要跑数十分钟，不能挂在 HTTP 请求上同步等：提交即落
一行 ``PENDING``，后台 worker 领取执行，客户端轮询取终态。本表就是这条链路的
**唯一持久真相**——进程重启后仍能回答"那次提交最终是什么结论"。

约定与 :mod:`app.persistence.input_pin_schema` 一致：声明式 ``TableLayout``、
列类型限定在批准范围、形状漂移 fail-closed、不建外键（引用的 design/revision
在另一条迁移链，跨链外键会让本表无法独立 apply）。

边界（红线相关）：

* ``report_json`` 存的是 :class:`app.tools.eda.orfs.OrfsReport` 的原样序列化，
  含 ``signoff=false`` / ``simulation_pass=false`` / ``timing_scope`` /
  ``drc_scope``。**不在本表重算或补全任何指标**：Runner 没给的就是 ``null``。
* ``status`` 只描述"这次 ORFS 运行走到哪一步"，与仿真 PASS 无关；
  ``SUCCEEDED`` 仅代表工具正常收尾并产出了完整 PPA，绝不表示设计被验证通过。
* 失败版本的行保留、不覆盖：重跑是一次新的 ``run_id``（红线 6）。
* ``runner_run_id`` 是 RunWorkspace 自己的编号，与队列的 ``run_id`` 不同源；
  两者都存，便于把 MySQL 行与 scratch 目录、Artifact run 命名空间对上。
"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

_STABLE = "char(32)"
_SCOPE = "varchar(191)"
_ACTOR = "varchar(191)"

ORFS_RUNS = TableLayout(
    name="platform_orfs_runs",
    columns=(
        C("run_id", _STABLE),
        C("scope_key", _SCOPE),
        C("tenant_id", "varchar(64)"),
        C("design_id", _STABLE),
        C("revision_id", _STABLE),
        C("top_module", "varchar(128)"),
        C("platform", "varchar(64)"),
        C("status", "varchar(16)"),
        C("requested_by", _ACTOR),
        C("params_json", "text"),
        C("runner_run_id", "varchar(128)", nullable=True),
        C("report_json", "mediumtext", nullable=True),
        C("reason", "varchar(500)"),
        C("created_at", "datetime(6)"),
        C("started_at", "datetime(6)", nullable=True),
        C("finished_at", "datetime(6)", nullable=True),
    ),
    indexes=(
        I("PRIMARY", ("run_id",)),
        I("orfs_run_scope", ("scope_key", "status", "created_at", "run_id")),
        I("orfs_run_design", ("design_id", "created_at", "run_id")),
    ),
)

ORFS_RUN_MIGRATIONS = (
    Migration("unified_18_orfs_runs", (ORFS_RUNS.ddl,), layouts=(ORFS_RUNS,)),
)

__all__ = ["ORFS_RUNS", "ORFS_RUN_MIGRATIONS"]
