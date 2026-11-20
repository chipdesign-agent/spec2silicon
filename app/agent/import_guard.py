"""生成代码的导入白名单（Phase 3.5 E1，Phase 4 前置）。

**这不是安全边界**：AST 静态扫描只能挡住"明显的越权导入"，挡不住精心构造的绕过
（动态 ``__import__`` 的变体、字符串拼接、恶意数据等）。真正的隔离要等 Docker sandbox
（Phase 6）。在 Docker 可用之前，按 ``docs/security.md`` 的约定：
**不要让本 Agent 处理来源不明的工程/输入**。

职责：
* :func:`check_source` —— 解析 AST，逐条判定 ``import`` / ``from ... import`` 是否在白名单内，
  并拦掉 ``eval`` / ``exec`` / ``compile`` / ``__import__`` 这些动态执行入口；
* :func:`inspect_testbench` —— 对"要落盘成测试文件"的源码做一次性体检，返回违规清单。

找不到违规 ≠ 安全；找到违规 = 一定拒绝（fail closed）。
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

#: 测试文件允许导入的顶层模块（与 ``examples/fifo/verification/fifo_test.py`` 对齐）
TESTBENCH_ALLOWED_ROOTS: frozenset[str] = frozenset(
    {
        "__future__",
        "hashlib",
        "os",
        "pathlib",
        "random",
        "sys",
        "cocotb",
        "app",
    }
)

#: 即使出现在白名单里也要单独盯住的"网络/进程/序列化"入口
DENIED_MODULES: frozenset[str] = frozenset(
    {
        "asyncio",
        "base64",
        "builtins",
        "ctypes",
        "http",
        "importlib",
        "marshal",
        "multiprocessing",
        "pickle",
        "requests",
        "shutil",
        "socket",
        "ssl",
        "subprocess",
        "tempfile",
        "urllib",
        "webbrowser",
        "yaml",
    }
)

#: 动态执行/反射入口：出现在 Call 位置即视为违规
DYNAMIC_CALLS: frozenset[str] = frozenset({"eval", "exec", "compile", "__import__"})


@dataclass(frozen=True)
class ImportViolation:
    """一条违规：位置 + 原因（供节点写入错误上下文，不抛不丢信息）。"""

    line: int
    detail: str

    def __str__(self) -> str:  # pragma: no cover - 便于人工阅读
        return f"第 {self.line} 行：{self.detail}"


@dataclass(frozen=True)
class SourceInspection:
    """一次体检结果；``ok`` 为真只代表"没扫出已知问题"。"""

    ok: bool
    violations: tuple[ImportViolation, ...] = ()
    modules: tuple[str, ...] = field(default_factory=tuple)

    @property
    def message(self) -> str:
        if self.ok:
            return "未发现白名单外的导入（静态扫描，不构成安全保证）"
        return "；".join(str(item) for item in self.violations)


def _root_of(module: str | None) -> str:
    if not module:
        return ""
    return module.split(".", 1)[0]


def check_source(
    source: str,
    *,
    allowed: frozenset[str] = TESTBENCH_ALLOWED_ROOTS,
    denied: frozenset[str] = DENIED_MODULES,
) -> SourceInspection:
    """解析源码并逐条检查导入。语法错误也按违规返回（不抛异常）。"""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        violation = ImportViolation(
            line=exc.lineno or 0, detail=f"源码无法解析为 Python 语法：{exc.msg}"
        )
        return SourceInspection(ok=False, violations=(violation,))

    violations: list[ImportViolation] = []
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                _judge(alias.name, node.lineno, violations, modules, allowed, denied)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                prefix = "." * node.level
                violations.append(
                    ImportViolation(
                        node.lineno, f"不允许相对导入：from {prefix}{node.module or ''}"
                    )
                )
                continue
            _judge(node.module or "", node.lineno, violations, modules, allowed, denied)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in DYNAMIC_CALLS
        ):
            violations.append(
                ImportViolation(node.lineno, f"不允许动态执行入口：{node.func.id}()")
            )
    return SourceInspection(ok=not violations, violations=tuple(violations), modules=tuple(modules))


def _judge(
    module: str,
    line: int,
    violations: list[ImportViolation],
    modules: list[str],
    allowed: frozenset[str],
    denied: frozenset[str],
) -> None:
    root = _root_of(module)
    if not root:
        violations.append(ImportViolation(line, "导入语句缺少模块名"))
        return
    modules.append(module)
    if root in denied:
        violations.append(ImportViolation(line, f"禁止导入模块：{module}（网络/进程/序列化）"))
        return
    if root not in allowed:
        violations.append(
            ImportViolation(line, f"模块 {module} 不在导入白名单内（允许：{sorted(allowed)}）")
        )


def inspect_testbench(source: str) -> SourceInspection:
    """测试文件的体检入口（语义与 :func:`check_source` 相同，名字表明用途）。"""
    return check_source(source)