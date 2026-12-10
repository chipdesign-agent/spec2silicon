"""store 手写的 SQL 列名必须落在迁移声明的表形状里。

P3 真存储集成第一次读 Task binding 就撞上 ``Unknown column 'scope_json'``：
``platform_verification_task_bindings`` 从来没有这一列，而 ``workflow_store`` 的两处
SELECT 都带着它；单元层全部用桩数据，所以看不见这类错。这里把
「SQL 引用的列 ⊆ 迁移声明的列」做成不依赖 mysql 的纯文本门禁，写错的当下就变红。

覆盖范围（也是边界）：SELECT 列表、INSERT 列与占位符个数（`{sep.join('%s' for _ in range(N))}` 会被静态
展开，展开不了的格式化字段只跳过计数、不猜）、UPDATE 的 SET 目标。
WHERE 里的列名、多表 JOIN 的裸列，以及历史迁移的裸 DDL 表（Task/Plan 主体）不在此列，
由 ``tests/integration/*_mysql.py`` 用真库盯。
"""

from __future__ import annotations

import inspect
import re
from types import ModuleType

from app.persistence import input_pin_schema, profiles_schema, workflow_schema
from app.verification import profile_store, workflow_store
from app.workflow.unified import input_pin_store

_JOIN = re.compile(r'"\s*\n\s*(?:f|r|rf|fr)?"')
_SELECT = re.compile(r"SELECT (?P<cols>.{0,800}?) FROM (?P<from>platform_[^\"]{0,400})", re.DOTALL)
_TABLE = re.compile(r"platform_\w+(?:\s+(?:AS\s+)?([a-z])\b)?")
_INSERT = re.compile(
    r'''INSERT INTO (?P<table>platform_\w+)\s*\((?P<cols>[^)]*?)\)\s*VALUES\s*\((?P<marks>[^"']*)''',
    re.DOTALL,
)
_UPDATE = re.compile(r"UPDATE (?P<table>platform_\w+) SET (?P<cols>.*?) WHERE", re.DOTALL)
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
#: `{','.join('%s' for _ in range(11))}` 这种动态拼法：占位符个数由 range 决定，连花括号一起展开。
_JOIN_RANGE = re.compile(
    r"""\{\s*['"][^'"]*['"]\s*\.\s*join\(\s*['"]%s['"]\s+for\s+\w+\s+in\s+range\((\d+)\)\s*\)\s*\}""",
)


def _declared_columns(*modules: ModuleType) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for module in modules:
        for name in dir(module):
            value = getattr(module, name)
            for migration in value if isinstance(value, tuple) else ():
                for layout in getattr(migration, "layouts", None) or ():
                    out[layout.name] = {column.name for column in layout.columns}
    return out


def _merge_literals(source: str) -> str:
    """把跨行拼接的相邻字面量并成一行，让一条 SQL 落在同一段文本里。"""

    for _ in range(8):
        joined = _JOIN.sub("", source)
        if joined == source:
            return source
        source = joined
    return source


def _fragments(module: ModuleType) -> dict[str, str]:
    return {name: _merge_literals(value) for name, value in vars(module).items()
            if name.isupper() and isinstance(value, str)}


def _expand(text: str, fragments: dict[str, str]) -> str:
    # 有界展开：常量互相引用时也不会无限递进，残留守卫字符不影响正则命中。
    for _ in range(4):
        expanded = text
        for name, value in fragments.items():
            expanded = expanded.replace("{" + name + "}", value)
        if expanded == text:
            return expanded
        text = expanded
    return text


def _tokens(raw: str) -> list[tuple[str | None, str]]:
    pairs: list[tuple[str | None, str]] = []
    for token in raw.split(","):
        alias, _, name = token.strip().rpartition(".")
        name = re.split(r"\s+AS\s+|\s+as\s+", name.strip())[0].strip()
        if _IDENT.match(name):
            pairs.append((alias or None, name))
    return pairs


def _select_targets(from_clause: str) -> tuple[str | None, dict[str, str]]:
    """返回单表名与别名→表映射；JOIN 多表时单表名为 ``None``。"""

    pairs = [(match.group(0).split()[0], match.group(1)) for match in _TABLE.finditer(from_clause)]
    aliases = {alias: table for table, alias in pairs if alias}
    if "JOIN" in from_clause.upper():
        return None, aliases
    return (pairs[0][0] if pairs else None), aliases


def _marker_count(clause: str) -> int | None:
    """占位符个数；还剩无法静态展开的格式化字段时返回 ``None``，交给集成用例盯。"""

    return None if "{" in clause else clause.count("%s")


def _normalize_dynamic(source: str) -> str:
    """把 ``{sep.join('%s' for _ in range(N))}`` 展开成 N 个真占位符，让计数能对上。"""

    return _JOIN_RANGE.sub(lambda hit: ",".join(["%s"] * int(hit.group(1))), source)


def _violations(source: str, layouts: dict[str, set[str]]) -> list[str]:
    problems: list[str] = []
    for match in _SELECT.finditer(source):
        table, aliases = _select_targets(match.group("from"))
        for alias, name in _tokens(match.group("cols")):
            owner = aliases.get(alias, table) if alias else table
            # 多表 JOIN 时 table 为 None：裸列无法定归属，交给集成用例盯。
            if owner in layouts and name not in layouts[owner]:
                problems.append(f"SELECT {name} 不在 {owner} 的声明列里")
    for match in _INSERT.finditer(source):
        table = match.group("table")
        if table not in layouts:
            continue
        columns = [name for _, name in _tokens(match.group("cols"))]
        problems.extend(f"INSERT {table} 写了未声明的列 {name}" for name in columns if name not in layouts[table])
        markers = _marker_count(match.group("marks"))
        if markers is not None and markers != len(columns):
            problems.append(f"INSERT {table} 列数 {len(columns)} 与占位符 {markers} 不一致")
    for match in _UPDATE.finditer(source):
        table = match.group("table")
        if table not in layouts:
            continue
        targets = [name for _, name in _tokens(re.sub(r"=[^,]*", "", match.group("cols")))]
        problems.extend(f"UPDATE {table} 写了未声明的列 {name}" for name in targets if name not in layouts[table])
    return problems


def _module_violations(module: ModuleType, layouts: dict[str, set[str]]) -> list[str]:
    source = _normalize_dynamic(_expand(_merge_literals(inspect.getsource(module)), _fragments(module)))
    return _violations(source, layouts)


#: 新增 store 时把它加进来，别等集成测试第一次跑才发现列名写错。
_TARGETS = (
    (workflow_store, "verification workflow store"),
    (profile_store, "simulator profile store"),
    (input_pin_store, "run input pin store"),
)

_LAYOUTS = _declared_columns(workflow_schema, profiles_schema, input_pin_schema)


def test_p3_tables_have_declared_shapes() -> None:
    # 形状表本身不能是空的，否则下面的断言会静默通过。
    assert {"platform_verification_task_bindings", "platform_verification_workflow_versions"} <= set(_LAYOUTS)
    assert "platform_simulator_profiles" in _LAYOUTS
    # P4 的 Run 冻结输入表也必须落在声明形状里，否则下面的列名断言会静默跳过它。
    assert "platform_run_input_pins" in _LAYOUTS
    # binding 表刻意不重复存 scope_json：作用域由 Task 行的 scope_json 校验。
    assert "scope_json" not in _LAYOUTS["platform_verification_task_bindings"]


def test_store_sql_columns_match_declared_layouts() -> None:
    for module, label in _TARGETS:
        assert not _module_violations(module, _LAYOUTS), f"{label}: {_module_violations(module, _LAYOUTS)}"


def test_guard_actually_flags_the_column_that_broke_integration() -> None:
    """负例：把 P3 集成真实踩到的错列塞回去，门禁必须报出来。"""

    fragments = _fragments(workflow_store)
    probe = _expand(
        'stmt = f"SELECT {_BINDING_COLUMNS},scope_json FROM platform_verification_task_bindings "\n'
        '       "WHERE task_id=%s"',
        fragments,
    )
    assert _violations(probe, _LAYOUTS) == ["SELECT scope_json 不在 platform_verification_task_bindings 的声明列里"]


def test_placeholder_counting_follows_the_dynamic_join_form() -> None:
    """动态拼占位符的 INSERT 不能被当成错数，而真的错数必须报出来。"""

    fragments = _fragments(workflow_store)
    table = "platform_verification_task_bindings"

    def probe(count: int) -> str:
        # 与 store 里真实写法同形：列名走常量展开，占位符走 join(range)。
        raw = ('stmt = f"INSERT INTO ' + table + ' ({_BINDING_COLUMNS}) VALUES '
               + "({','.join('%s' for _ in range(" + str(count) + "))})\",")
        return _normalize_dynamic(_expand(raw, fragments))

    assert _violations(probe(11), _LAYOUTS) == []
    assert _violations(probe(10), _LAYOUTS) == [f"INSERT {table} 列数 11 与占位符 10 不一致"]

    # 无法静态展开的字段不得猜：宁可不判，也不能误报。
    opaque = _normalize_dynamic('stmt = "INSERT INTO ' + table + ' (task_id) VALUES ({placeholders})"')
    assert _violations(opaque, _LAYOUTS) == []
