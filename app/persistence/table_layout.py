"""新增表的声明式 DDL 与只读形状核验；不解析或重写历史 DDL。"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pymysql

from app.errors import ConfigurationError

_IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
_TYPE = re.compile(r"(?:char\([1-9][0-9]*\)|varchar\([1-9][0-9]*\)|int|bigint|text|mediumtext|datetime\(6\))\Z")


def identifier(value: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError("schema 标识符非法")
    return f"`{value}`"


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    nullable: bool = False

    def __post_init__(self) -> None:
        identifier(self.name)
        if not _TYPE.fullmatch(self.type):
            raise ValueError("新增表列类型不在批准范围")

    @property
    def ddl(self) -> str:
        return f"{identifier(self.name)} {self.type.upper()} {'NULL' if self.nullable else 'NOT NULL'}"


@dataclass(frozen=True)
class Index:
    name: str
    columns: tuple[str, ...]
    unique: bool = False

    def __post_init__(self) -> None:
        if self.name != "PRIMARY":
            identifier(self.name)
        if not self.columns or len(set(self.columns)) != len(self.columns):
            raise ValueError("索引列不能为空或重复")
        for column in self.columns:
            identifier(column)

    @property
    def ddl(self) -> str:
        prefix = "PRIMARY KEY" if self.name == "PRIMARY" else (
            f"{'UNIQUE ' if self.unique else ''}KEY {identifier(self.name)}"
        )
        return f"{prefix} ({', '.join(identifier(c) for c in self.columns)})"


@dataclass(frozen=True)
class ForeignKey:
    name: str
    columns: tuple[str, ...]
    target: str
    target_columns: tuple[str, ...]

    def __post_init__(self) -> None:
        for value in (self.name, self.target, *self.columns, *self.target_columns):
            identifier(value)
        if not self.columns or len(self.columns) != len(self.target_columns):
            raise ValueError("外键列数量不匹配")

    @property
    def ddl(self) -> str:
        return (
            f"CONSTRAINT {identifier(self.name)} FOREIGN KEY ({', '.join(map(identifier, self.columns))}) "
            f"REFERENCES {identifier(self.target)} ({', '.join(map(identifier, self.target_columns))}) "
            "ON DELETE RESTRICT ON UPDATE RESTRICT"
        )


@dataclass(frozen=True)
class TableLayout:
    name: str
    columns: tuple[Column, ...]
    indexes: tuple[Index, ...]
    foreign_keys: tuple[ForeignKey, ...] = ()

    def __post_init__(self) -> None:
        identifier(self.name)
        names = {column.name for column in self.columns}
        if not names or len(names) != len(self.columns):
            raise ValueError("表列不能为空或重复")
        if sum(index.name == "PRIMARY" for index in self.indexes) != 1:
            raise ValueError("新增资产表必须有一个主键")
        if len({index.name for index in self.indexes}) != len(self.indexes):
            raise ValueError("索引名不能重复")
        if len({fk.name for fk in self.foreign_keys}) != len(self.foreign_keys):
            raise ValueError("外键名不能重复")
        for index in self.indexes:
            if not set(index.columns) <= names:
                raise ValueError("索引引用未知列")
        for fk in self.foreign_keys:
            if not set(fk.columns) <= names:
                raise ValueError("外键引用未知列")
            if not any(index.columns[:len(fk.columns)] == fk.columns for index in self.indexes):
                raise ValueError("外键必须显式声明前缀索引，禁止隐式索引漂移")

    @property
    def ddl(self) -> str:
        parts = [item.ddl for item in (*self.columns, *self.indexes, *self.foreign_keys)]
        return (
            f"CREATE TABLE IF NOT EXISTS {identifier(self.name)} (\n    "
            + ",\n    ".join(parts)
            + "\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin"
        )

    def verify(self, conn: pymysql.connections.Connection) -> bool:
        """缺表返回 False；已存在但任一列/索引/外键漂移立即拒绝，绝不修表。"""
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT ENGINE,TABLE_COLLATION,TABLE_TYPE,CREATE_OPTIONS FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s", (self.name,),
            )
            table = cursor.fetchone()
            if table is None:
                return False
            if tuple(table[key] for key in ("ENGINE", "TABLE_COLLATION", "TABLE_TYPE", "CREATE_OPTIONS")) != (
                "InnoDB", "utf8mb4_bin", "BASE TABLE", "",
            ):
                self._drift("table_options")
            cursor.execute(
                "SELECT COLUMN_NAME,COLUMN_TYPE,IS_NULLABLE,COLUMN_DEFAULT,EXTRA,"
                "GENERATION_EXPRESSION,COLLATION_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION", (self.name,),
            )
            columns = cursor.fetchall()
            expected_columns = [
                (c.name, c.type, "YES" if c.nullable else "NO", None, "", "",
                 "utf8mb4_bin" if c.type.startswith(("char", "varchar", "text", "mediumtext")) else None)
                for c in self.columns
            ]
            actual_columns = [tuple(row[key] for key in (
                "COLUMN_NAME", "COLUMN_TYPE", "IS_NULLABLE", "COLUMN_DEFAULT", "EXTRA",
                "GENERATION_EXPRESSION", "COLLATION_NAME",
            )) for row in columns]
            if actual_columns != expected_columns:
                self._drift("columns")
            cursor.execute(
                "SELECT INDEX_NAME,NON_UNIQUE,SEQ_IN_INDEX,COLUMN_NAME,SUB_PART,COLLATION,"
                "INDEX_TYPE,IS_VISIBLE,EXPRESSION FROM information_schema.STATISTICS "
                "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s", (self.name,),
            )
            actual_indexes = sorted(tuple(row[key] for key in (
                "INDEX_NAME", "NON_UNIQUE", "SEQ_IN_INDEX", "COLUMN_NAME", "SUB_PART", "COLLATION",
                "INDEX_TYPE", "IS_VISIBLE", "EXPRESSION",
            )) for row in cursor.fetchall())
            expected_indexes = sorted(
                (i.name, 0 if i.unique or i.name == "PRIMARY" else 1, seq, col, None, "A", "BTREE", "YES", None)
                for i in self.indexes for seq, col in enumerate(i.columns, 1)
            )
            if actual_indexes != expected_indexes:
                self._drift("indexes")
            cursor.execute(
                "SELECT k.CONSTRAINT_NAME,k.ORDINAL_POSITION,k.COLUMN_NAME,k.REFERENCED_TABLE_NAME,"
                "k.REFERENCED_COLUMN_NAME,r.UPDATE_RULE,r.DELETE_RULE,"
                "(k.REFERENCED_TABLE_SCHEMA=DATABASE()) AS local_target "
                "FROM information_schema.KEY_COLUMN_USAGE k "
                "JOIN information_schema.REFERENTIAL_CONSTRAINTS r "
                "ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME "
                "AND r.TABLE_NAME=k.TABLE_NAME "
                # 外键复用同名唯一索引时，KEY_COLUMN_USAGE 会为那个约束本身再出一行
                # REFERENCED_* 为 NULL 的记录；不过滤就与真正的外键行混在一起，排序直接崩，
                # 外键漂移也就无从判定。只保留真正的外键行，缺失/多余/规则漂移照样落不平等。
                "WHERE k.TABLE_SCHEMA=DATABASE() AND k.TABLE_NAME=%s "
                "AND k.REFERENCED_TABLE_NAME IS NOT NULL", (self.name,),
            )
            actual_fks = sorted(tuple(row[key] for key in (
                "CONSTRAINT_NAME", "ORDINAL_POSITION", "COLUMN_NAME", "REFERENCED_TABLE_NAME",
                "REFERENCED_COLUMN_NAME", "UPDATE_RULE", "DELETE_RULE", "local_target",
            )) for row in cursor.fetchall())
            expected_fks = sorted(
                (fk.name, seq, col, fk.target, target, "RESTRICT", "RESTRICT", 1)
                for fk in self.foreign_keys
                for seq, (col, target) in enumerate(zip(fk.columns, fk.target_columns, strict=True), 1)
            )
            if actual_fks != expected_fks:
                self._drift("foreign_keys")
            cursor.execute(
                "SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND CONSTRAINT_TYPE='CHECK'", (self.name,),
            )
            if cursor.fetchone() is not None:
                self._drift("unexpected_checks")
            cursor.execute(
                "SELECT TRIGGER_NAME FROM information_schema.TRIGGERS "
                "WHERE EVENT_OBJECT_SCHEMA=DATABASE() AND EVENT_OBJECT_TABLE=%s", (self.name,),
            )
            if cursor.fetchone() is not None:
                self._drift("unexpected_triggers")
        return True

    def _drift(self, section: str) -> None:
        raise ConfigurationError("迁移表形状不匹配，拒绝自动修复或补标记", table=self.name, section=section)
