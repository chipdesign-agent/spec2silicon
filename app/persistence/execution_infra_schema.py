"""Execution Infrastructure 表结构迁移。

新增表：
- platform_execution_environments: 执行环境注册
- platform_sandbox_instances: 沙箱实例状态机
- platform_sandbox_leases: 沙箱级租约

全部走声明式 :class:`~app.persistence.table_layout.TableLayout`：统一迁移链里
``unified_12`` 之后**禁止裸 DDL**（:func:`app.persistence.reentrant_migrations`
的 ``_preflight`` 会整链拒绝），且形状核验要求列没有 DEFAULT——因此默认值
（原 ``DEFAULT ''`` / ``DEFAULT 'active'`` / ``BOOLEAN DEFAULT FALSE``）一律
下移到写入侧由 store 显式给值。
"""
from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

_ENVIRONMENTS = TableLayout(
    name="platform_execution_environments",
    columns=(
        C("environment_id", "varchar(128)"),
        C("name", "varchar(120)"),
        C("description", "varchar(500)"),
        C("runtime_type", "varchar(32)"),
        C("image_reference", "varchar(512)"),
        C("image_digest", "char(71)"),
        C("toolchain_json", "mediumtext"),
        C("capability_bindings_json", "text"),
        C("resource_profile_id", "varchar(64)"),
        C("security_profile_id", "varchar(64)"),
        C("version", "int"),
        C("status", "varchar(32)"),
        C("created_at", "datetime(6)"),
        C("updated_at", "datetime(6)"),
    ),
    indexes=(
        I("PRIMARY", ("environment_id", "version")),
        I("exec_env_status", ("status",)),
        I("exec_env_capability", ("image_digest",)),
    ),
)

_INSTANCES = TableLayout(
    name="platform_sandbox_instances",
    columns=(
        C("instance_id", "varchar(128)"),
        C("environment_id", "varchar(128)"),
        C("environment_version", "int"),
        C("run_id", "varchar(128)"),
        C("attempt_id", "varchar(128)"),
        C("job_id", "varchar(128)"),
        C("container_id", "varchar(128)"),
        C("container_name", "varchar(128)"),
        C("state", "varchar(32)"),
        C("resource_profile_id", "varchar(64)"),
        C("security_profile_id", "varchar(64)"),
        C("fencing_token", "int"),
        C("history_json", "mediumtext"),
        C("created_at", "datetime(6)"),
        C("started_at", "datetime(6)", nullable=True),
        C("finished_at", "datetime(6)", nullable=True),
        C("last_heartbeat_at", "datetime(6)", nullable=True),
        C("exit_code", "int", nullable=True),
        C("failure_reason", "varchar(500)"),
    ),
    indexes=(
        I("PRIMARY", ("instance_id",)),
        I("sandbox_inst_state", ("state",)),
        I("sandbox_inst_run", ("run_id",)),
        I("sandbox_inst_job", ("job_id",)),
        I("sandbox_inst_env", ("environment_id", "environment_version")),
        I("sandbox_inst_heartbeat", ("last_heartbeat_at",)),
    ),
)

_LEASES = TableLayout(
    name="platform_sandbox_leases",
    columns=(
        C("lease_id", "varchar(128)"),
        C("instance_id", "varchar(128)"),
        C("worker_id", "varchar(128)"),
        C("fencing_token", "int"),
        C("state", "varchar(32)"),
        C("acquired_at", "datetime(6)"),
        C("heartbeat_at", "datetime(6)"),
        C("expires_at", "datetime(6)"),
        C("released_at", "datetime(6)", nullable=True),
        # 原为 BOOLEAN DEFAULT FALSE：布尔列不在批准类型内，且形状核验禁止
        # DEFAULT，改为 0/1 的 int 并由 acquire() 显式写入。
        C("result_submitted", "int"),
        C("result_fencing_token", "int", nullable=True),
    ),
    indexes=(
        I("PRIMARY", ("lease_id",)),
        I("sandbox_lease_instance", ("instance_id",), unique=True),
        I("sandbox_lease_worker", ("worker_id",)),
        I("sandbox_lease_state", ("state", "expires_at")),
        I("sandbox_lease_fencing", ("instance_id", "fencing_token")),
    ),
)

EXECUTION_INFRA_MIGRATIONS = (
    Migration(
        "exec_infra_01_environments", (_ENVIRONMENTS.ddl,), layouts=(_ENVIRONMENTS,),
    ),
    Migration(
        "exec_infra_02_instances", (_INSTANCES.ddl,), layouts=(_INSTANCES,),
    ),
    Migration(
        "exec_infra_03_leases", (_LEASES.ddl,), layouts=(_LEASES,),
    ),
)
