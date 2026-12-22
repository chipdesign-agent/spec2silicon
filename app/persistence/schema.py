"""显式 schema 迁移清单、checksum 与只读校验（阶段 4）。

阶段 4 起 schema 不再在服务启动时隐式创建：

* 建表与写迁移标记**只**发生在迁移命令里（``python -m app.persistence.migrate
  schema-apply``）；应用启动只做只读校验；
* 每个迁移的 checksum 是 DDL 文本的 sha256（只折叠空白，不改语义），落在
  ``platform_schema_migrations``；历史迁移的 DDL 被改动时拒绝继续，而不是静默重放；
* 校验失败一律 ``ConfigurationError``，并给出"先执行迁移"的下一步，不自动修复。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import pymysql

from app.errors import ConfigurationError
from app.persistence.table_layout import TableLayout

#: 迁移标记表：所有 profile 共用同一张表，迁移名全局唯一。
MIGRATIONS_TABLE = "platform_schema_migrations"

MIGRATIONS_TABLE_DDL = f"""
CREATE TABLE IF NOT EXISTS `{MIGRATIONS_TABLE}` (
    migration  VARCHAR(64) NOT NULL,
    checksum   CHAR(64) NOT NULL,
    applied_at DATETIME(6) NOT NULL,
    PRIMARY KEY (migration)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
"""

#: 失败时给出的下一步命令（部署文档与 runbook 使用同一句）。
MIGRATION_HINT = "python -m app.persistence.migrate schema-apply"

_TABLE_PATTERN = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?([A-Za-z0-9_]+)`?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Migration:
    """一次可重复执行（幂等）的 DDL 变更单元。"""

    name: str
    statements: tuple[str, ...]
    layouts: tuple[TableLayout, ...] = ()
    preconditions: tuple[TableLayout, ...] = ()

    def __post_init__(self) -> None:
        if self.layouts and len(self.statements) != len(self.layouts):
            raise ValueError("可重入迁移的 DDL 数量必须与声明式表布局一致")
        if self.preconditions and (
            not self.layouts or len(self.preconditions) != len(self.layouts)
        ):
            raise ValueError("迁移前置表布局必须与目标布局逐项对应")

    @property
    def checksum(self) -> str:
        return checksum_of(self.statements)

    @property
    def tables(self) -> tuple[str, ...]:
        """迁移声明的表名，按出现顺序去重；用于启动时的存在性校验。"""

        found: list[str] = []
        for statement in self.statements:
            for table in _TABLE_PATTERN.findall(statement):
                if table not in found:
                    found.append(table)
        return tuple(found)


def checksum_of(statements: Iterable[str]) -> str:
    """DDL 文本的 sha256；折叠空白，避免纯排版调整改写历史。"""

    digest = hashlib.sha256()
    for statement in statements:
        digest.update(" ".join(statement.split()).encode())
        digest.update(b";")
    return digest.hexdigest()


def table_names(conn: pymysql.connections.Connection) -> set[str]:
    """当前库的表名集合；``SHOW TABLES`` 的列名不固定，取第一列。"""

    with conn.cursor() as cursor:
        cursor.execute("SHOW TABLES")
        return {str(next(iter(row.values()))) for row in cursor.fetchall()}


def applied_migrations(
    conn: pymysql.connections.Connection, *, table: str = MIGRATIONS_TABLE
) -> dict[str, str]:
    """读取已应用迁移；标记表缺失即视为"尚未迁移"。"""

    if table not in table_names(conn):
        raise ConfigurationError(
            f"缺少迁移标记表 {table}：库尚未初始化，请先执行迁移",
            hint=MIGRATION_HINT,
        )
    with conn.cursor() as cursor:
        cursor.execute(f"SELECT migration, checksum FROM `{table}`")
        return {str(row["migration"]): str(row["checksum"]) for row in cursor.fetchall()}


def verify_migrations(
    conn: pymysql.connections.Connection,
    migrations: Sequence[Migration],
    *,
    scope: str,
) -> dict[str, str]:
    """只读校验：迁移标记齐全且 checksum 一致、声明的表都存在。

    不建表、不改列、不补标记：任何不符都让调用方 fail-closed。
    """

    applied = applied_migrations(conn)
    missing: list[str] = []
    mismatched: list[dict[str, str]] = []
    for migration in migrations:
        stored = applied.get(migration.name)
        if stored is None:
            missing.append(migration.name)
        elif stored != migration.checksum:
            mismatched.append(
                {
                    "migration": migration.name,
                    "stored": stored,
                    "expected": migration.checksum,
                }
            )
    tables = table_names(conn)
    missing_tables = [
        table
        for migration in migrations
        for table in migration.tables
        if table not in tables
    ]
    if missing or mismatched or missing_tables:
        raise ConfigurationError(
            f"{scope} schema 未就绪：请先执行迁移，启动路径不做隐式建表",
            hint=MIGRATION_HINT,
            missing_migrations=missing,
            mismatched_migrations=mismatched,
            missing_tables=sorted(set(missing_tables)),
        )
    for migration in migrations:
        for layout in migration.layouts:
            if not layout.verify(conn):
                raise ConfigurationError("迁移布局对应的表缺失", table=layout.name)
    return applied


def verify_migration_checkpoint(
    applied: dict[str, str],
    *,
    required: Sequence[Migration],
    optional: Sequence[Migration] = (),
) -> tuple[Migration, ...]:
    """校验完整的必需迁移和连续的可选迁移前缀，不推测未登记的 DDL。"""
    known = {migration.name for migration in (*required, *optional)}
    if unknown := applied.keys() - known:
        raise ConfigurationError("存在未知迁移标记，拒绝确认库存版本", migrations=sorted(unknown))
    ready = list(required)
    gap = False
    for migration in optional:
        if migration.name not in applied:
            gap = True
        elif gap:
            raise ConfigurationError("迁移检查点不连续", migration=migration.name)
        else:
            ready.append(migration)
    for migration in ready:
        if applied.get(migration.name) != migration.checksum:
            raise ConfigurationError("迁移标记缺失或 checksum 不匹配", migration=migration.name)
    return tuple(ready)


@dataclass(frozen=True)
class MigrationPreview:
    name: str
    checksum: str
    statement_count: int
    state: str
    existing_tables: tuple[str, ...]
    missing_tables: tuple[str, ...]
    requires_schema_review: bool


@dataclass(frozen=True)
class MigrationDryRun:
    """只读库存，不是生产迁移许可或完整列/索引校验结果。"""

    migrations: tuple[MigrationPreview, ...]
    unknown_markers: tuple[str, ...]
    errors: tuple[str, ...]
    schema_version: int = 1
    read_only: bool = True
    inspection: str = "migration_checksums_and_table_presence"

    @property
    def consistent(self) -> bool:
        return not self.errors


def preview_migrations(
    conn: pymysql.connections.Connection,
    migrations: Sequence[Migration],
    *,
    recognized: Sequence[Migration] = (),
) -> MigrationDryRun:
    """列出待迁移/半迁移/漂移；只执行 SHOW/SELECT，不补标记或执行 DDL。

    ``recognized`` 用于同一数据库中独立管理的 Artifact 索引迁移；这些标记仍须
    校验 checksum，不因属于另一条迁移链就接受未知版本。ALTER/DML 的具体布局
    不由表存在性推测，显式要求后续 schema review。
    """
    catalogue = (*migrations, *recognized)
    names = [item.name for item in catalogue]
    if len(set(names)) != len(names):
        raise ConfigurationError("迁移预检清单存在重复名称")
    tables = table_names(conn)
    applied = applied_migrations(conn) if MIGRATIONS_TABLE in tables else {}
    unknown = tuple(sorted(applied.keys() - set(names)))
    errors = [f"unknown:{name}" for name in unknown]
    for item in recognized:
        if item.name in applied:
            if applied[item.name] != item.checksum:
                errors.append(f"checksum:{item.name}")
            if any(table not in tables for table in item.tables):
                errors.append(f"missing_tables:{item.name}")
    previews: list[MigrationPreview] = []
    gap = False
    for item in migrations:
        present = tuple(table for table in item.tables if table in tables)
        missing = tuple(table for table in item.tables if table not in tables)
        stored = applied.get(item.name)
        if stored is None:
            gap = True
            state = "partial" if present else "pending"
            if present:
                errors.append(f"unmarked_tables:{item.name}")
        elif stored != item.checksum:
            state = "checksum_mismatch"
            errors.append(f"checksum:{item.name}")
        elif gap:
            state = "gap"
            errors.append(f"non_contiguous:{item.name}")
        elif missing:
            state = "drift"
            errors.append(f"missing_tables:{item.name}")
        else:
            state = "applied"
        previews.append(MigrationPreview(
            name=item.name, checksum=item.checksum, statement_count=len(item.statements),
            state=state, existing_tables=present, missing_tables=missing,
            requires_schema_review=any(not _TABLE_PATTERN.match(sql.strip()) for sql in item.statements),
        ))
    return MigrationDryRun(migrations=tuple(previews), unknown_markers=unknown, errors=tuple(errors))


def apply_migrations(
    conn: pymysql.connections.Connection, migrations: Sequence[Migration]
) -> tuple[str, ...]:
    """执行缺失的迁移并写标记；已应用且 checksum 一致时跳过（幂等）。

    checksum 变化表示历史迁移被改动：拒绝继续，避免"重放一半"的半迁移库。
    """

    if any(migration.layouts for migration in migrations):
        from app.persistence.reentrant_migrations import apply_checked_migrations, _preflight
        from app.persistence.identity_schema import IDENTITY_MIGRATIONS, IDENTITY_STEP_LAYOUT
        from app.persistence.model_connection_schema import MODEL_MIGRATIONS
        from app.persistence.provision_schema import PROVISION_MIGRATIONS
        identity_names = {item.name for item in (*IDENTITY_MIGRATIONS, *MODEL_MIGRATIONS, *PROVISION_MIGRATIONS)}
        identity = tuple(item for item in migrations if item.name in identity_names)
        if identity:
            if not conn.get_autocommit():
                raise ConfigurationError("身份 DDL 必须使用独立 autocommit 连接")
            ordinary = tuple(item for item in migrations if item.name not in identity_names)
            _preflight(conn, identity, step_layout=IDENTITY_STEP_LAYOUT, recognized=migrations)
            performed = apply_migrations(conn, ordinary) if ordinary else ()
            identity_performed = apply_checked_migrations(conn, identity, step_layout=IDENTITY_STEP_LAYOUT, recognized=migrations)
            return (*performed, *identity_performed)
        return apply_checked_migrations(conn, migrations)
    existing_tables = table_names(conn)
    applied = (
        applied_migrations(conn)
        if MIGRATIONS_TABLE in existing_tables
        else {}
    )
    # 先校验整份清单，再执行任何 DDL；避免前面的迁移已落地、后面的 checksum 才报错。
    for migration in migrations:
        stored = applied.get(migration.name)
        if stored is not None and stored != migration.checksum:
            raise ConfigurationError(
                "迁移 checksum 与库内记录不一致，拒绝重放已应用的迁移",
                migration=migration.name,
                stored=stored,
                expected=migration.checksum,
            )
    if MIGRATIONS_TABLE not in existing_tables:
        with conn.cursor() as cursor:
            cursor.execute(MIGRATIONS_TABLE_DDL)
    performed: list[str] = []
    for migration in migrations:
        stored = applied.get(migration.name)
        if stored is not None:
            if stored != migration.checksum:
                raise ConfigurationError(
                    "迁移 checksum 与库内记录不一致，拒绝重放已应用的迁移",
                    migration=migration.name,
                    stored=stored,
                    expected=migration.checksum,
                )
            continue
        for statement in migration.statements:
            with conn.cursor() as cursor:
                cursor.execute(statement)
        with conn.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO `{MIGRATIONS_TABLE}` (migration, checksum, applied_at)"
                " VALUES (%s, %s, %s)",
                (
                    migration.name,
                    migration.checksum,
                    datetime.now(UTC).replace(tzinfo=None),
                ),
            )
        performed.append(migration.name)
    return tuple(performed)


__all__ = [
    "MIGRATION_HINT",
    "MIGRATIONS_TABLE",
    "MIGRATIONS_TABLE_DDL",
    "Migration",
    "MigrationDryRun",
    "MigrationPreview",
    "applied_migrations",
    "apply_migrations",
    "checksum_of",
    "preview_migrations",
    "table_names",
    "verify_migration_checkpoint",
    "verify_migrations",
]
