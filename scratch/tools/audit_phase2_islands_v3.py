"""Phase 2 Stage A v3：修正版可达性。

v2 的两处漏判，本版修掉：
  F1  包 __init__.py 未随子模块导入而被标记可达（import app.sandbox.controller
      一定先执行 app/sandbox/__init__.py，其顶层 import 闭包随之加载）
  F2  root 集合缺 `-m app.` / console_scripts 入口（文档与 pyproject 声明的真实入口）

新增输入：CLI_ROOTS（来自 grep '-m app.' 与 pyproject [project.scripts]）
"""

import ast
import subprocess
from collections import defaultdict, deque
from pathlib import Path

REPO = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
DST = REPO / "scratch/tools/phase2a_islands_v3.md"
SCAN_DIRS = ["app", "scripts", "tests", "bench"]

# grep -rn 'python -m app\.' 在 Makefile/docs/scripts/app 里的真实入口
CLI_ROOTS = {
    "app.persistence.migrate", "app.storage.migrate",
    "app.api.v3.serve", "app.scheduling.serve",
    "app.workflow.unified.cli", "app.settings.rotate", "app.settings.providers",
    "app.tools.eda.bundle", "app.tools.eda.job_simulation",
    "app.tools.eda.job_lint", "app.tools.eda.job_advanced",
}

mod_files: dict[str, Path] = {}
edges: dict[str, set[str]] = defaultdict(set)
has_main: set[str] = set()
texts: dict[Path, str] = {}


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


def ancestors(mod: str) -> list[str]:
    """返回该模块导入时会被执行的包 init 链（仅存在于扫描集内的）。"""
    parts = mod.split(".")
    out = []
    for i in range(1, len(parts)):
        pkg = ".".join(parts[:i])
        if pkg in mod_files and mod_files[pkg].name == "__init__.py":
            out.append(pkg)
    return out


listing = subprocess.run(
    ["git", "-C", str(REPO), "ls-files", "*.py"],
    check=True, capture_output=True, text=True,
).stdout.split()

for rel in listing:
    if not rel.startswith(tuple(f"{d}/" for d in SCAN_DIRS)):
        continue
    if "__pycache__" in rel or "/fixtures/" in rel:
        continue
    path = REPO / rel
    if not path.exists():
        continue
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

live = set(mod_files)
edges = {s: {d for d in t if d in live} for s, t in edges.items()}
rev: dict[str, set[str]] = defaultdict(set)
for s, ds in edges.items():
    for d in ds:
        rev[d].add(s)

api_apps = {m for m, p in mod_files.items() if p.match("app/api/*/app.py") or p.match("app/api/app.py")}
roots = ({m for m in has_main if m.startswith(("app.", "scripts."))} | api_apps
           | {m for m in CLI_ROOTS if m in live})

reached_by: dict[str, set[str]] = defaultdict(set)
for r in sorted(roots):
    seen = {r}
    q = deque([r])
    while q:
        cur = q.popleft()
        # F1 修正：任意模块可达 -> 其包 init 链也必然执行，init 的 import 继续传导
        for nxt in list(edges.get(cur, ())) + ancestors(cur):
            if nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    for m in seen:
        reached_by[m].add(r)

isl = []
for m in sorted(x for x in live if x.startswith("app.")):
    if reached_by.get(m):
        continue
    p = mod_files[m]
    n = len(texts[p].splitlines())
    tst = sorted(i for i in rev.get(m, ()) if i.startswith(("tests.", "bench.")))
    isl.append((m, n, len(tst), mod_files[m].name == "__init__.py"))

sbx = [x for x in isl if x[0].startswith("app.sandbox")]

lines = ["# Phase 2 Stage A v3 — 修正版不可达岛（含包 init 传导 + CLI 入口）", ""]
lines.append(f"root 数 {len(roots)}（v2 为 38）；模块总数 {len(live)}；"
             f"岛 {len(isl)} 个 / {sum(x[1] for x in isl)} 行（v2 为 75 / 12045）")
lines.append(f"其中包 init {sum(1 for x in isl if x[3])} 个；`app.sandbox*` "
             f"{len(sbx)} 个 / {sum(x[1] for x in sbx)} 行\n")
lines.append("## 1. 修正后仍生产不可达的 app/ 模块")
lines.append("| 模块 | 行数 | 测试导入方 | 是否包 init |")
lines.append("|---|---|---|---|")
for m, n, tc, ispi in isl:
    lines.append(f"| `{m}` | {n} | {tc} | {'是' if ispi else '否'} |")

lines.append("\n## 2. v2 -> v3 被救回的模块（原判死，实为随包加载或被 CLI 入口带动）")
rescued = [m for m in sorted(x for x in live if x.startswith("app.")) if reached_by.get(m)
           and m in {"app.sandbox", "app.sandbox.recovery", "app.k8s", "app.api", "app.api.v3",
                     "app.tools.eda.job_simulation", "app.tools.eda.job_lint",
                     "app.tools.eda.job_advanced", "app.verification.packages.collector",
                     "app.observability", "app.protocols", "app.registry", "app.state",
                     "app.canvas", "app.events", "app.settings", "app.storage",
                     "app.workflow", "app.workflow.unified"}]
for m in rescued:
    rs = sorted(reached_by[m])
    lines.append(f"- `{m}` ← {', '.join(f'`{r}`' for r in rs[:4])}")

lines.append("\n## 3. app/sandbox 模块归属（修正后）")
lines.append("| 模块 | 行数 | 可达 root |")
lines.append("|---|---|---|")
for m in sorted(x for x in live if x.startswith("app.sandbox")):
    n = len(texts[mod_files[m]].splitlines())
    rs = sorted(reached_by.get(m, ()))
    lines.append(f"| `{m}` | {n} | {', '.join(f'`{r}`' for r in rs[:5]) if rs else '— 不可达 —'} |")

lines.append("\n## 4. 关键相邻模块可达性（不得删边界，修正后）")
for m in ["app.persistence.execution_infra_store", "app.tools.eda.managed_provider",
          "app.tools.eda.execution_provider", "app.k8s.job_controller", "app.k8s.runtime_adapter",
          "app.verification.execution_store", "app.verification.execution_service",
          "app.verification.execution_models", "app.runtime.run_query",
          "app.sandbox.leases", "app.sandbox.recovery", "app.sandbox.lifecycle",
          "app.sandbox.orchestrator", "app.sandbox.instance", "app.sandbox.cleanup",
          "app.sandbox.runtime_adapter", "app.sandbox.orchestrating_executor",
          "app.models.reference.fifo_model", "app.verification.serial_drivers"]:
    if m not in live:
        lines.append(f"- `{m}`：**不在扫描集**")
        continue
    rs = sorted(reached_by.get(m, ()))
    lines.append(f"- `{m}`：{'✅ ' + str(len(rs)) + ' root' if rs else '❌ 不可达'}")

DST.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("written", DST)
print(f"islands={len(isl)} lines={sum(x[1] for x in isl)} (v2: 75 / 12045)")
