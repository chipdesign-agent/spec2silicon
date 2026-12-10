"""Simulator Profile 与远程 EDA Provider 的追加迁移（unified_15）。

约定与 :mod:`app.persistence.workflow_schema` 一致：声明式 ``TableLayout``、
外键显式前缀索引、列类型限定、漂移 fail-closed。

边界：

* Simulator Profile 是**产品侧可选配置**，其不可变配方落在版本表；
  ``app/tools/eda/profiles.py`` 的静态批准目录仍是唯一能解析真实命令的地方，
  Profile 只能引用已注册 simulator/Adapter，绝不接受任意 shell；
* ``default_version = 0`` 表示尚未指定默认，避免为「空指针」再引入可空外键；
* Provider 不重建身份表：``platform_eda_provider_versions`` 外键指向既有
  ``platform_registry_entries (tenant_id, entry_id)``（``tenant_id`` 长度与
  ``platform_db.SCOPE_ID_LENGTH`` 一致，反向导入会成环故此处按值锁定）；
* 不复制 LLM Provider 表，也不在本模块做探测调度。
"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import ForeignKey as FK
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

#: 与 ``app.persistence.platform_db.SCOPE_ID_LENGTH`` 保持一致；外键列类型必须逐字匹配。
_TENANT_LEN = 24
_STABLE = "char(32)"
_ACTOR = "varchar(191)"
_DIGEST = "char(71)"

SIMULATOR_PROFILES = TableLayout(
    "platform_simulator_profiles",
    (
        C("profile_id", _STABLE),
        C("scope_key", "varchar(191)"),
        C("name", "varchar(64)"),
        C("display_name", "varchar(128)"),
        C("description", "varchar(2000)"),
        C("status", "varchar(16)"),
        C("default_version", "int"),
        C("head_version", "int"),
        C("version", "bigint"),
        C("checksum", _DIGEST),
        C("created_by", _ACTOR), C("created_at", "datetime(6)"),
        C("updated_by", _ACTOR), C("updated_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("profile_id",)),
        I("simulator_profile_name", ("scope_key", "name"), True),
        I("simulator_profile_list", ("scope_key", "status", "updated_at", "profile_id")),
    ),
)

SIMULATOR_PROFILE_VERSIONS = TableLayout(
    "platform_simulator_profile_versions",
    (
        C("profile_version_id", _STABLE),
        C("profile_id", _STABLE),
        C("scope_key", "varchar(191)"),
        C("version", "int"),
        C("simulator", "varchar(64)"),
        C("hdl_standard", "varchar(32)"),
        C("config_json", "mediumtext"),
        C("capabilities_json", "text"),
        C("resources_json", "text"),
        C("status", "varchar(16)"),
        C("checksum", _DIGEST),
        C("message", "varchar(500)"),
        C("created_by", _ACTOR), C("created_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("profile_version_id",)),
        # 与外键同名的显式索引：(profile_id, version) 等候选都是前缀匹配，
        # 交给 InnoDB 自选会让「复用哪个索引」变成隐式漂移，这里按既有约定锁死。
        I("simulator_profile_version_profile", ("profile_id",)),
        I("simulator_profile_version_number", ("profile_id", "version"), True),
        I("simulator_profile_version_content", ("profile_id", "checksum"), True),
        I("simulator_profile_version_scope", ("scope_key", "profile_id", "version")),
    ),
    (
        FK("simulator_profile_version_profile", ("profile_id",), SIMULATOR_PROFILES.name,
           ("profile_id",)),
    ),
)

EDA_PROVIDER_VERSIONS = TableLayout(
    "platform_eda_provider_versions",
    (
        C("provider_version_id", _STABLE),
        C("tenant_id", f"varchar({_TENANT_LEN})"),
        C("provider_id", "varchar(64)"),
        C("scope_key", "varchar(191)"),
        C("version", "int"),
        C("vendor", "varchar(64)"),
        C("protocol", "varchar(32)"),
        C("adapter_version", "varchar(64)"),
        C("endpoint", "varchar(255)"),
        C("secret_ref", "varchar(191)"),
        C("capabilities_json", "text"),
        C("timeouts_json", "text"),
        C("status", "varchar(16)"),
        C("checksum", _DIGEST),
        C("created_by", _ACTOR), C("created_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("provider_version_id",)),
        I("eda_provider_version_number", ("tenant_id", "provider_id", "version"), True),
        I("eda_provider_version_provider", ("tenant_id", "provider_id")),
        I("eda_provider_version_scope", ("scope_key", "provider_id", "version")),
    ),
    (
        FK("eda_provider_version_provider", ("tenant_id", "provider_id"), "platform_registry_entries",
           ("tenant_id", "entry_id")),
    ),
)

EDA_PROVIDER_PROBES = TableLayout(
    "platform_eda_provider_probes",
    (
        C("probe_id", _STABLE),
        C("scope_key", "varchar(191)"),
        C("tenant_id", f"varchar({_TENANT_LEN})"),
        C("provider_id", "varchar(64)"),
        C("provider_version_id", _STABLE),
        C("state", "varchar(16)"),
        C("remote_job_id", "varchar(191)", True),
        C("result_json", "mediumtext"),
        C("result_checksum", _DIGEST),
        C("capability_digest", _DIGEST, True),
        C("started_at", "datetime(6)"),
        C("finished_at", "datetime(6)", True),
        C("created_by", _ACTOR),
    ),
    (
        I("PRIMARY", ("probe_id",)),
        I("eda_provider_probe_version", ("provider_version_id",)),
        I("eda_provider_probe_list", ("scope_key", "provider_id", "started_at", "probe_id")),
    ),
    (
        FK("eda_provider_probe_version", ("provider_version_id",), EDA_PROVIDER_VERSIONS.name,
           ("provider_version_id",)),
    ),
)

_LAYOUTS = (
    SIMULATOR_PROFILES,
    SIMULATOR_PROFILE_VERSIONS,
    EDA_PROVIDER_VERSIONS,
    EDA_PROVIDER_PROBES,
)

PROFILE_MIGRATIONS = (
    Migration("unified_15_profiles_providers", tuple(t.ddl for t in _LAYOUTS), layouts=_LAYOUTS),
)

__all__ = [
    "EDA_PROVIDER_PROBES",
    "EDA_PROVIDER_VERSIONS",
    "PROFILE_MIGRATIONS",
    "SIMULATOR_PROFILES",
    "SIMULATOR_PROFILE_VERSIONS",
]
