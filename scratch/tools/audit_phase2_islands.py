"""Phase 2 Stage A v2：全仓不可达岛 + 入口归属（哪个 root 让它可达）+ 动态导入扫描。"""

import ast
import re
from collections import defaultdict, deque
from pathlib import Path

REPO = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
DST = REPO / "scratch/tools/phase2a_islands.md"
SCAN_DIRS = ["app", "scripts", "tests", "bench"]

mod_files: dict[str, Path] = {}
edges: dict[str, set[str]] = defaultdict(set)
has_main: set[str] = set()
texts: dict[Path, str] = {}
dyn: list[tuple[str, str]] = []


def to_module(path: Path) -> str:
    rel = path.relative_to(REPO).with_suffix("")
    return ".".join(p for p in rel.parts if p != "__init__")


def resolve(node, cur_mod: str, is_pkg: bool) -> list[str]:
    out: list[str] = []
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    base = node.module or ""
    level = node.level or 0
    if level == 0:
        if base:
            out.append(base)
            out.extend(f"{base}.{a.name}" for a in node.names)
        else:
            out.extend(a.name for a in node.names)
        return out
    parts = cur_mod.split(".")
    if not is_pkg:
        parts = parts[:-1]
    if level > 1:
        parts = parts[: len(parts) - (level - 1)]
    prefix = ".".join(parts)
    full = f"{prefix}.{base}" if (prefix and base) else (base or prefix)
    if full:
        out.append(full)
        out.extend(f"{full}.{a.name}" for a in node.names)
    return out


paths = []
for d in SCAN_DIRS:
    base = REPO / d
    if base.exists():
        paths.extend(p for p in base.rglob("*.py") if "__pycache__" not in p.parts and "fixtures" not in p.parts)

for path in sorted(paths):
    mod = to_module(path)
    mod_files.setdefault(mod, path)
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
            edges[mod].update(resolve(node, mod, is_pkg))
        if isinstance(node, ast.If) and "__main__" in (ast.get_source_segment(src, node.test) or ""):
            has_main.add(mod)
        if isinstance(node, ast.Call):
            fn = node.func
            name = getattr(fn, "attr", None) or getattr(fn, "id", None)
            if name in {"import_module", "__import__"}:
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        dyn.append((mod, arg.value))

live = set(mod_files)
edges = {s: {d for d in t if d in live} for s, t in edges.items()}
rev: dict[str, set[str]] = defaultdict(set)
for s, ds in edges.items():
    for d in ds:
        rev[d].add(s)

api_apps = {m for m, p in mod_files.items() if p.match("app/api/*/app.py") or p.match("app/api/app.py")}
roots = {m for m in has_main if m.startswith(("app.", "scripts."))} | api_apps

# per-root reachability sets
reached_by: dict[str, set[str]] = defaultdict(set)
for r in sorted(roots):
    seen = {r}
    q = deque([r])
    while q:
        cur = q.popleft()
        for nxt in edges.get(cur, ()):
            if nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    for m in seen:
        reached_by[m].add(r)

lines = ["# Phase 2 Stage A v2 — 不可达岛、入口归属、动态导入\n"]
lines.append(f"root 数 {len(roots)}；模块总数 {len(live)}；含动态导入调用 {len(dyn)} 处\n")

lines.append("## 1. app/ 下生产不可达模块（无任何 root 可传导）")
lines.append("| 模块 | 行数 | 测试导入方数 | 备注 |")
lines.append("|---|---|---|---|")
isl = []
for m in sorted(x for x in live if x.startswith("app.")):
    if reached_by.get(m):
        continue
    p = mod_files[m]
    n = len(texts[p].splitlines())
    tst = sorted(i for i in rev.get(m, ()) if i.startswith(("tests.", "bench.")))
    isl.append((m, n, len(tst)))
for m, n, tc in isl:
    lines.append(f"| `{m}` | {n} | {tc} | |")
total = sum(n for _, n, _ in isl)
lines.append(f"\n**合计 {len(isl)} 个模块 / {total} 行**（其中 `app.sandbox*` 占 "
             f"{sum(n for m, n, _ in isl if m.startswith('app.sandbox'))} 行）\n")

lines.append("## 2. app/sandbox 各模块的 root 归属（判断绑在哪代 API 上）")
lines.append("| 模块 | 行数 | 可到达它的 root |")
lines.append("|---|---|---|")
for m in sorted(x for x in live if x.startswith("app.sandbox")):
    n = len(texts[mod_files[m]].splitlines())
    rs = sorted(reached_by.get(m, ()))
    lines.append(f"| `{m}` | {n} | {', '.join(f'`{r}`' for r in rs) if rs else '—'} |")

lines.append("\n## 3. 关键相邻模块可达性（三条不得删边界）")
for m in ["app.persistence.execution_infra_store", "app.tools.eda.managed_provider",
          "app.k8s.job_controller", "app.k8s.runtime_adapter", "app.scheduling.serve",
          "app.verification.execution_store", "app.runtime.isolation", "app.runtime.workspace"]:
    if m not in live:
        lines.append(f"- `{m}`：**模块不存在于扫描集**")
        continue
    rs = sorted(reached_by.get(m, ()))
    lines.append(f"- `{m}`：{'✅ ' + str(len(rs)) + ' root ' + ', '.join(f'`{r}`' for r in rs[:6]) if rs else '❌ 不可达'}")

lines.append("\n## 4. 动态导入扫描（防静态图漏判）")
if dyn:
    for m, v in dyn:
        lines.append(f"- `{m}` → `{v}`")
else:
    lines.append("- 未发现 `importlib.import_module` / `__import__` 的字符串常量调用")
rx = re.compile(r"import_module|__import__|exec\(|eval\(")
hits = [p.relative_to(REPO).as_posix() for p in texts if rx.search(texts[p])]
lines.append(f"- 含 `import_module/__import__/exec/eval` 字样的文件 {len(hits)} 个：{', '.join(f'`{h}`' for h in hits[:25])}")

DST.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("written", DST, "islands:", len(isl), "lines:", total)
