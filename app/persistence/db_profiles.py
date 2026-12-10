"""MySQL 运行 profile（main / test / scratch）与破坏性操作守卫。

一套 MySQL 实例承载三个 schema：

* ``cda_main``：生产，账号无 DDL 权限，破坏性操作一律拒绝；
* ``cda_test``：测试，账号可 DDL；每次由迁移脚本重建；
* ``cda_scratch``：演练，账号可 DDL，必须显式选择。

配置命名（``CDA_MYSQL_<PROFILE>_*``）：

* ``main`` 优先读 ``CDA_MYSQL_MAIN_*``，缺失时回退旧的 ``CDA_MYSQL_*``；
* ``test`` / ``scratch`` **只**读各自的 ``CDA_MYSQL_TEST_*`` / ``CDA_MYSQL_SCRATCH_*``，
  不回退到 ``main`` 的库名与账号——避免"以为在测试库，实际写生产"。
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Protocol

from app.errors import ConfigurationError

PROFILE_ENV = "CDA_MYSQL_PROFILE"
ENV_PREFIX = "CDA_MYSQL"
DEFAULT_PORT = 3306

#: 生产库执行 DDL 的显式开关；只允许临时打开，默认关闭。
PRODUCTION_DDL_ENV = "CDA_ALLOW_MAIN_DDL"

_SUFFIXES = ("HOST", "PORT", "USER", "PASSWORD", "DATABASE")


class DatabaseProfile(StrEnum):
    MAIN = "main"
    TEST = "test"
    SCRATCH = "scratch"


@dataclass(frozen=True)
class DatabaseCredentials:
    profile: DatabaseProfile
    host: str
    user: str
    password: str
    database: str
    port: int = DEFAULT_PORT

    @property
    def disposable(self) -> bool:
        return self.profile is not DatabaseProfile.MAIN


class MySQLTarget(Protocol):
    """平台库与 Artifact 索引共有的连接目标字段。"""

    @property
    def profile(self) -> DatabaseProfile: ...

    @property
    def host(self) -> str: ...

    @property
    def port(self) -> int: ...

    @property
    def database(self) -> str: ...


def require_same_mysql_target(
    platform: MySQLTarget,
    artifacts: MySQLTarget,
    *,
    mode: str,
) -> None:
    """拒绝同名 profile 指向不同实例或 schema 的装配。"""

    expected = {
        "profile": platform.profile.value,
        "host": platform.host.strip().casefold(),
        "port": int(platform.port),
        "database": platform.database,
    }
    actual = {
        "profile": artifacts.profile.value,
        "host": artifacts.host.strip().casefold(),
        "port": int(artifacts.port),
        "database": artifacts.database,
    }
    if expected != actual:
        raise ConfigurationError(
            f"{mode} 的平台库与 Artifact 索引必须使用同一 MySQL profile、实例与 schema",
            expected=expected,
            actual=actual,
        )


def resolve_profile(
    profile: DatabaseProfile | str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> DatabaseProfile:
    """显式参数优先，其次 ``CDA_MYSQL_PROFILE``，默认 ``main``。"""

    if isinstance(profile, DatabaseProfile):
        return profile
    source = os.environ if env is None else env
    raw = (profile if profile is not None else source.get(PROFILE_ENV) or "main")
    normalized = str(raw).strip().lower()
    try:
        return DatabaseProfile(normalized)
    except ValueError as exc:
        raise ConfigurationError(
            f"{PROFILE_ENV} 只接受 main / test / scratch", value=raw
        ) from exc


def _name(profile: DatabaseProfile, suffix: str) -> str:
    return f"{ENV_PREFIX}_{profile.value.upper()}_{suffix}"


def _base_name(suffix: str) -> str:
    return f"{ENV_PREFIX}_{suffix}"


def _lookup(
    source: Mapping[str, str], profile: DatabaseProfile, suffix: str
) -> str | None:
    value = source.get(_name(profile, suffix))
    if value is not None:
        return value.strip()
    if profile is DatabaseProfile.MAIN:
        base = source.get(_base_name(suffix))
        return None if base is None else base.strip()
    return None


def credentials_from_env(
    env: Mapping[str, str] | None = None,
    *,
    profile: DatabaseProfile | str | None = None,
) -> DatabaseCredentials | None:
    """解析某个 profile 的连接参数；完全未配置返回 ``None``。"""

    source = os.environ if env is None else env
    selected = resolve_profile(profile, env=source)
    values = {suffix: _lookup(source, selected, suffix) for suffix in _SUFFIXES}
    if not any(values[suffix] for suffix in ("HOST", "USER", "DATABASE")):
        return None
    missing: list[str] = []
    for suffix in ("HOST", "USER", "DATABASE"):
        if values[suffix]:
            continue
        missing.append(_name(selected, suffix))
        if selected is DatabaseProfile.MAIN:
            # main 仍兼容旧 CDA_MYSQL_*；报错同时列出两个可接受的变量名。
            missing.append(_base_name(suffix))
    if missing:
        raise ConfigurationError(
            f"MySQL {selected.value} profile 配置不完整", missing=missing
        )
    raw_port = values["PORT"] or str(DEFAULT_PORT)
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ConfigurationError(
            f"{_name(selected, 'PORT')} 必须是整数", value=raw_port
        ) from exc
    if not 0 < port < 65536:
        raise ConfigurationError("MySQL 端口越界", value=port)
    return DatabaseCredentials(
        profile=selected,
        host=str(values["HOST"]),
        user=str(values["USER"]),
        password=str(values["PASSWORD"] or ""),
        database=str(values["DATABASE"]),
        port=port,
    )


def migration_credentials_from_env(
    env: Mapping[str, str] | None = None,
    *,
    profile: DatabaseProfile | str | None = None,
) -> DatabaseCredentials | None:
    """解析迁移专用凭据；未提供迁移账号时沿用运行账号。

    main 的运行账号按部署契约只有 DML 权限，显式迁移应另外配置
    ``CDA_MYSQL_MAIN_MIGRATION_USER/PASSWORD``。test/scratch 通常直接使用
    各自可 DDL 的运行账号。
    """

    source = os.environ if env is None else env
    credentials = credentials_from_env(source, profile=profile)
    if credentials is None:
        return None
    prefix = f"{ENV_PREFIX}_{credentials.profile.value.upper()}_MIGRATION"
    raw_user = (source.get(f"{prefix}_USER") or "").strip()
    raw_password = source.get(f"{prefix}_PASSWORD")
    if not raw_user and raw_password is None:
        return credentials
    if not raw_user or not raw_password:
        raise ConfigurationError(
            "迁移账号配置不完整：必须同时提供 USER 与 PASSWORD",
            profile=credentials.profile.value,
        )
    return replace(credentials, user=raw_user, password=raw_password)


def require_disposable_name(
    name: str,
    *,
    profile: DatabaseProfile | str,
    kind: str = "数据库",
) -> None:
    """破坏性操作只允许名字含 test/scratch 的 main 之外目标；不提供 force。"""

    selected = resolve_profile(profile)
    candidate = (name or "").strip()
    if not candidate:
        raise ConfigurationError(f"破坏性操作必须显式给出{kind}名")
    lowered = candidate.lower()
    if selected is DatabaseProfile.TEST:
        if "test" not in lowered:
            raise ConfigurationError(
                f"测试 profile 的{kind}名必须包含 test，拒绝清空/重置", name=candidate
            )
        return
    if selected is DatabaseProfile.SCRATCH:
        if "scratch" not in lowered:
            raise ConfigurationError(
                f"演练 profile 的{kind}名必须包含 scratch，拒绝清空/重置", name=candidate
            )
        return
    raise ConfigurationError(
        f"生产{kind}禁止清空/重置，且不提供 force", name=candidate
    )


def require_unified_scratch_name(database: str, *, profile: DatabaseProfile | str) -> str:
    """隔离演练的数据库名返回随机编号，供对象桶做同目标核验。"""
    match = re.fullmatch(r"cda_unified_scratch_([0-9a-f]{12})", database)
    if resolve_profile(profile) is not DatabaseProfile.SCRATCH or match is None:
        raise ConfigurationError("统一执行演练只允许专用 scratch 库")
    return match[1]


def require_unified_schema_target(
    database: str,
    *,
    profile: DatabaseProfile | str,
    allow_test: bool = False,
) -> None:
    """统一 schema 仅用于专用 scratch，或显式授权的实时 test 历史迁移。"""

    selected = resolve_profile(profile)
    if selected is DatabaseProfile.SCRATCH:
        require_unified_scratch_name(database, profile=selected)
        return
    if selected is DatabaseProfile.TEST and allow_test and database == "cda_test":
        return
    raise ConfigurationError(
        "统一 schema 只允许专用 scratch 库或显式授权的 cda_test",
        database=database,
        profile=selected.value,
    )


def require_disposable(
    database: str,
    *,
    profile: DatabaseProfile | str,
    allow_production: bool = False,
    env: Mapping[str, str] | None = None,
) -> None:
    """建表/清空前校验库名；main 仅允许显式生产迁移开关。"""

    selected = resolve_profile(profile, env=env)
    if selected is not DatabaseProfile.MAIN:
        require_disposable_name(database, profile=selected, kind="数据库")
        return
    name = (database or "").strip()
    if not name:
        raise ConfigurationError("破坏性操作必须显式给出数据库名")
    if not allow_production:
        raise ConfigurationError(
            "生产库禁止建表/清空；如确需迁移请显式加 --allow-production", database=name
        )
    source = os.environ if env is None else env
    if (source.get(PRODUCTION_DDL_ENV) or "").strip() != "1":
        raise ConfigurationError(
            f"生产库迁移需要 {PRODUCTION_DDL_ENV}=1 且使用可 DDL 的专用账号；"
            "破坏性重置/清空不提供 force",
            database=name,
        )


__all__ = [
    "DEFAULT_PORT",
    "DatabaseCredentials",
    "DatabaseProfile",
    "ENV_PREFIX",
    "MySQLTarget",
    "PRODUCTION_DDL_ENV",
    "PROFILE_ENV",
    "credentials_from_env",
    "migration_credentials_from_env",
    "require_disposable",
    "require_disposable_name",
    "require_same_mysql_target",
    "require_unified_schema_target",
    "require_unified_scratch_name",
    "resolve_profile",
]
