"""Phase 2 Stage A 只读审计：静态导入图 + 生产可达性 + 符号引用分级。

不写任何被测代码，只输出报告。入口判定采用可复核的硬规则：
  root = (app/ 或 scripts/ 下含 `if __name__ == "__main__"` 的模块) ∪ app/api/**/app.py
"""

import ast
import re
from collections import defaultdict, deque
from pathlib import Path

REPO = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
DST = REPO / "scratch/tools/phase2a_sandbox_reference_audit.md"

SCAN_DIRS = ["app", "scripts", "tests", "bench"]
DOC_GLOBS = ["docs/*.md", "*.md"]

mod_files: dict[str, Path] = {}
file_mod: dict[Path, str] = {}
edges: dict[str, set[str]] = defaultdict(set)      # module -> imported modules
has_main: set[str] = set()
texts: dict[Path, str] = {}


def to_module(path: Path) -> str:
    rel = path.relative_to(REPO).with_suffix("")
    parts = [p for p in rel.parts if p != "__init__"]
    return ".".join(parts)


def collect_files() -> list[Path]:
    found = []
    for d in SCAN_DIRS:
        base = REPO / d
        if not base.exists():
            continue
        for p in base.rglob("*.py"):
            if any(seg in {"__pycache__", ".venv", "node_modules", "fixtures"} for seg in p.parts):
                continue
            found.append(p)
    return sorted(found)


def resolve_abs(node, cur_mod: str, is_pkg: bool) -> list[str]:
    """Resolve Import / ImportFrom (incl. relative) to absolute module names."""
    out = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            out.append(alias.name)
        return out
    level = node.level or 0
    if node.module:
        base = node.module
    else:
        base = ""
    if level == 0:
        if base:
            out.append(base)
            for alias in node.names:
                out.append(f"{base}.{alias.name}")
        else:
            for alias in node.names:
                out.append(alias.name)
        return out
    pkg_parts = cur_mod.split(".")
    if not is_pkg:
        pkg_parts = pkg_parts[:-1]
    pkg_parts = pkg_parts[: len(pkg_parts) - (level - 1)] if level > 1 else pkg_parts
    prefix = ".".join(pkg_parts)
    for alias in node.names:
        full = f"{prefix}.{alias.name}" if prefix else alias.name
        out.append(full)
    if base:
        full = f"{prefix}.{base}" if prefix else base
        out.append(full)
        for alias in node.names:
            out.append(f"{full}.{alias.name}")
    return out


for path in collect_files():
    mod = to_module(path)
    mod_files.setdefault(mod, path)
    file_mod[path] = mod
    try:
        src = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        src = path.read_text(encoding="utf-8", errors="replace")
    texts[path] = src
    try:
        tree = ast.parse(src)
    except SyntaxError:
        continue
    is_pkg = path.name == "__init__.py"
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for target in resolve_abs(node, mod, is_pkg):
                edges[mod].add(target)
        if isinstance(node, ast.If):
            seg = ast.get_source_segment(src, node.test) or ""
            if "__main__" in seg:
                has_main.add(mod)

# second pass: drop edges that point at nonexistent modules
live = set(mod_files)
edges = {src: {d for d in dst if d in live} for src, dst in edges.items()}
rev: dict[str, set[str]] = defaultdict(set)
for src, dsts in edges.items():
    for d in dsts:
        rev[d].add(src)

api_apps = {m for m, p in mod_files.items() if p.match("app/api/*/app.py") or p.match("app/api/app.py")}
roots = {m for m in has_main if m.startswith(("app.", "scripts."))} | api_apps

reach: dict[str, str | None] = {r: None for r in sorted(roots)}
q = deque(sorted(roots))
while q:
    cur = q.popleft()
    for nxt in sorted(edges.get(cur, ())):
        if nxt not in reach:
            reach[nxt] = cur
            q.append(nxt)


def path_of(mod: str) -> list[str]:
    chain = [mod]
    seen = {mod}
    while reach.get(chain[-1]) is not None:
        parent = reach[chain[-1]]
        if parent in seen:
            break
        chain.append(parent)
        seen.add(parent)
    return list(reversed(chain))


def classify_files(pattern: str) -> dict[str, int]:
    buckets = {"app": 0, "scripts": 0, "tests": 0, "bench": 0, "docs": 0}
    rx = re.compile(pattern)
    for d in SCAN_DIRS:
        base = REPO / d
        if not base.exists():
            continue
        for p in base.rglob("*.py"):
            if any(seg in {"__pycache__", ".venv", "node_modules"} for seg in p.parts):
                continue
            if p in texts and rx.search(texts[p]):
                top = p.relative_to(REPO).parts[0]
                buckets[top] = buckets.get(top, 0) + 1
    for glob in DOC_GLOBS:
        for p in REPO.glob(glob):
            if rx.search(p.read_text(encoding="utf-8", errors="replace")):
                buckets["docs"] += 1
    return buckets


sbx = sorted(m for m in live if m.startswith("app.sandbox"))
lines = ["# Phase 2 Stage A — app/sandbox 生产引用审计（只读）\n"]
lines.append("## 0. 方法")
lines.append(f"- 扫描范围：`{'`, `'.join(SCAN_DIRS)}` 下全部 `.py`（排除 `__pycache__` / `.venv` / `node_modules` / `tests/fixtures`），共 {len(texts)} 文件")
lines.append("- 解析：`ast` 抽取 `import` / `from-import`（含相对导入归一化）构建模块级导入图")
lines.append(f"- 入口定义（root）：含 `if __name__ == \"__main__\"` 的 `app/` 或 `scripts/` 模块 ∪ `app/api/**/app.py` → 共 {len(roots)} 个 root")
lines.append("- 可达性：从 root 做 BFS 闭包；不可达 = 无任何生产入口可传导到该模块")
lines.append("")
lines.append("## 1. 模块级结论")
lines.append("| 模块 | 行数 | 生产导入方 | 测试导入方 | 生产可达 |")
lines.append("|---|---|---|---|---|")
for m in sbx:
    p = mod_files[m]
    n = len(texts[p].splitlines())
    importers = rev.get(m, set())
    prod = sorted(i for i in importers if i.startswith(("app.", "scripts.")) and not i.startswith("app.sandbox"))
    sandbox_inner = sorted(i for i in importers if i.startswith("app.sandbox"))
    test = sorted(i for i in importers if i.startswith(("tests.", "bench.")))
    tag = "✅ " + " → ".join(path_of(m)) if m in reach else "❌ 不可达"
    lines.append(
        f"| `{m}` | {n} | {len(prod)}{': ' + ', '.join(f'`{x}`' for x in prod) if prod else ''} "
        f"| {len(test)} | {tag} |"
    )
    if sandbox_inner:
        lines.append(f"| ↳ 内部被引用 | | {len(sandbox_inner)}: {', '.join(f'`{x}`' for x in sandbox_inner)} | | |")
lines.append("")
lines.append("## 2. 待核符号的生产/测试引用分布（按文件数）")
sbx_init = mod_files.get("app.sandbox")
names: list[str] = []
if sbx_init is not None:
    for node in ast.parse(texts[sbx_init]).body:
        if isinstance(node, ast.ImportFrom):
            names.extend(alias.name for alias in node.names)
names = sorted(set(names))
for nm in names:
    b = classify_files(rf"\b{re.escape(nm)}\b")
    lines.append(f"- `{nm}`: app={b['app']} scripts={b['scripts']} tests={b['tests']} bench={b['bench']} md={b['docs']}")
lines.append("")
lines.append("## 3. 入口 root 清单")
for r in sorted(roots):
    lines.append(f"- `{r}`{'（__main__）' if r in has_main else ''}")

DST.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("written", DST, "sandbox modules:", len(sbx), "roots:", len(roots), "reachable:", len(reach))
