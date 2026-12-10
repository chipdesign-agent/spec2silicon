"""远程执行与回执的追加迁移（unified_16b）。

Plan §4 要求 ``unified_16`` 系列把「一次执行到底发生了什么」永久落库：
``remote_executions``（远程作业身份与对账状态）、``execution_receipts``（typed receipts）。
Run 的输入快照已由 ``unified_16_run_input_pins`` 的 ``platform_run_input_pins`` 承担，
阶段证据发布已由 ``unified_06_stage_publication`` 承担——本迁移**不复制**那两份真相，
只补尚未存在的执行侧表格（红线 6：不覆盖历史、不伪造）。

约定与 :mod:`app.persistence.input_pin_schema` 一致：声明式 ``TableLayout``、
外键显式前缀索引、列类型限定、形状漂移 fail-closed。

边界：

* 一条 attempt 最多绑定一条远程执行（``UNIQUE(attempt_id)``）：超时后必须先
  lookup/reconcile 同一条记录，不能因为「没收到回复」就创建第二个作业；
* ``remote_job_id`` 一旦回写就与 provider 版本一起唯一（``UNIQUE(provider_version_id,
  remote_job_id)``）：两个 attempt 共用一个远程作业会让证据归属变成猜测；
* 回执只存**摘要与脱敏正文**，凭据、原始 header、任意远程 artifact URL 一律不落库；
* ``platform_execution_leases`` 是恢复用的当前持有者视图，不替代统一调度自己的
  Job/Attempt 租约：它只回答「这个远程作业现在归谁收尾」；
* 历史 Run（本迁移之前）没有执行行，读回为「未登记」，不做补写。
"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import ForeignKey as FK
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

_STABLE = "char(32)"
_ACTOR = "varchar(191)"
_DIGEST = "char(71)"

REMOTE_EXECUTIONS = TableLayout(
    "platform_remote_executions",
    (
        C("execution_id", _STABLE),
        C("scope_key", "varchar(191)"),
        C("run_id", _STABLE),
        C("stage_id", "varchar(64)"),
        C("attempt_id", _STABLE),
        C("provider_version_id", _STABLE),
        C("transport", "varchar(24)"),
        C("state", "varchar(16)"),
        C("remote_job_id", "varchar(191)", True),
        C("idempotency_key_sha256", _DIGEST),
        C("input_digest", _DIGEST),
        C("attempt_identity", _DIGEST),
        C("fencing_token", "bigint"),
        C("outcome_code", "varchar(48)", True),
        C("result_digest", _DIGEST, True),
        C("payload_json", "mediumtext"),
        C("submitted_at", "datetime(6)"),
        C("updated_at", "datetime(6)"),
        C("finished_at", "datetime(6)", True),
    ),
    (
        I("PRIMARY", ("execution_id",)),
        I("remote_execution_attempt", ("attempt_id",), True),
        # 外键 target 列由这条唯一索引的最左前缀覆盖，不再单列建索引（避免隐式漂移）。
        I("remote_execution_job", ("provider_version_id", "remote_job_id"), True),
        I("remote_execution_run", ("run_id",)),
        I("remote_execution_sweep", ("state", "updated_at", "execution_id")),
        I("remote_execution_list", ("scope_key", "run_id", "stage_id", "execution_id")),
    ),
    (
        FK("remote_execution_run", ("run_id",), "platform_unified_runs", ("run_id",)),
        FK("remote_execution_provider", ("provider_version_id",), "platform_eda_provider_versions",
           ("provider_version_id",)),
    ),
)

EXECUTION_RECEIPTS = TableLayout(
    "platform_execution_receipts",
    (
        C("receipt_id", _STABLE),
        C("scope_key", "varchar(191)"),
        C("execution_id", _STABLE),
        C("run_id", _STABLE),
        C("stage_id", "varchar(64)"),
        C("kind", "varchar(24)"),
        C("transport", "varchar(24)"),
        C("seq", "bigint"),
        C("request_digest", _DIGEST),
        C("response_digest", _DIGEST),
        C("outcome", "varchar(24)"),
        C("remote_job_id", "varchar(191)", True),
        C("payload_json", "mediumtext"),
        C("payload_checksum", _DIGEST),
        C("actor", _ACTOR),
        C("occurred_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("receipt_id",)),
        I("receipt_identity", ("execution_id", "seq"), True),
        I("receipt_execution", ("execution_id",)),
        I("receipt_list", ("scope_key", "run_id", "occurred_at", "receipt_id")),
        I("receipt_kind", ("run_id", "stage_id", "kind", "seq")),
    ),
    (
        FK("receipt_execution", ("execution_id",), REMOTE_EXECUTIONS.name, ("execution_id",)),
    ),
)

EXECUTION_LEASES = TableLayout(
    "platform_execution_leases",
    (
        C("execution_id", _STABLE),
        C("scope_key", "varchar(191)"),
        C("run_id", _STABLE),
        C("stage_id", "varchar(64)"),
        C("attempt_id", _STABLE),
        C("worker_id", _ACTOR),
        C("session_id", _STABLE),
        C("fencing_token", "bigint"),
        C("state", "varchar(16)"),
        C("heartbeat_at", "datetime(6)"),
        C("expires_at", "datetime(6)"),
        C("released_at", "datetime(6)", True),
    ),
    (
        I("PRIMARY", ("execution_id",)),
        I("execution_lease_attempt", ("attempt_id",), True),
        I("execution_lease_scope", ("scope_key", "run_id", "stage_id")),
        I("execution_lease_expiry", ("state", "expires_at", "execution_id")),
    ),
    (
        # execution_id 即主键，外键前缀索引由 PRIMARY 满足。
        FK("execution_lease_execution", ("execution_id",), REMOTE_EXECUTIONS.name, ("execution_id",)),
    ),
)

_LAYOUTS = (REMOTE_EXECUTIONS, EXECUTION_RECEIPTS, EXECUTION_LEASES)

EXECUTION_MIGRATIONS = (
    Migration("unified_16b_remote_executions", tuple(t.ddl for t in _LAYOUTS), layouts=_LAYOUTS),
)

__all__ = [
    "EXECUTION_LEASES",
    "EXECUTION_MIGRATIONS",
    "EXECUTION_RECEIPTS",
    "REMOTE_EXECUTIONS",
]
