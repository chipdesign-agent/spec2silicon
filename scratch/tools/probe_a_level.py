"""Phase 2C 删除前核查：A 级候选的导入方、动态引用与文档/运维承诺。

只读。不修改任何文件。输出到 scratch/tools/probe_a_level.out。
"""

from __future__ import annotations

import ast
import subprocess
from collections import defaultdict
from pathlib import Path

REPO = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
OUT = REPO / "scratch/tools/probe_a_level.out"
SCAN_DIRS = ("app", "scripts", "tests", "bench", "examples")

GROUPS: dict[str, list[str]] = {
    "A1(K1 沙箱编排簇)": [
        "app.sandbox.orchestrating_executor",
        "app.sandbox.orchestrator",
        "app.sandbox.cleanup",
        "app.sandbox.leases",
        "app.sandbox.lifecycle",
        "app.sandbox.instance",
    ],
    "A4(Run 查询/投影)": ["app.runtime.run_query", "app.models.run_projection"],
    "A5(零散无导入方)": [
        "app.api.v2.store",
        "app.tools.eda.cli",
        "app.tools.eda.waveform",
        "app.security.bootstrap",
    ],
    "B2(Provider 抽象, 本轮不删但依赖 A1)": [
        "app.tools.eda.managed_provider",
        "app.tools.eda.execution_provider",
    ],
    "保护(A2/A3 已裁决不删)": [
        "app.k8s",
        "app.k8s.job_controller",
        "app.k8s.runtime_adapter",
        "app.sandbox.runtime_adapter",
        "app.persistence.execution_infra_store",
    ],
}
TARGETS = {m for group in GROUPS.values() for m in group}


def to_module(path: Path) -> str:
    rel = path.relative_to(REPO).with_suffix("")
    return ".".join(p for p in rel.parts if p != "__init__")


def resolve(node: ast.AST, cur_mod: str, is_pkg: bool) -> list[str]:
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


files: dict[str, Path] = {}
texts: dict[Path, str] = {}
importers: dict[str, set[str]] = defaultdict(set)

tracked = subprocess.run(
    ["git", "-C", str(REPO), "ls-files", "*.py"],
    check=True, capture_output=True, text=True,
).stdout.split()
paths = {REPO / rel for rel in tracked}
for extra in ("tests", "app", "scripts", "bench", "examples"):
    paths |= set((REPO / extra).rglob("*.py"))

for path in sorted(paths):
    if not path.is_file() or "__pycache__" in path.parts:
        continue
    if path.relative_to(REPO).parts[0] not in SCAN_DIRS:
        continue
    mod = to_module(path)
    files.setdefault(mod, path)
    try:
        src = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        continue
    texts[path] = src
    try:
        tree = ast.parse(src)
    except SyntaxError:
        continue
    is_pkg = path.name == "__init__.py"
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for target in resolve(node, mod, is_pkg):
                if target in TARGETS:
                    importers[target].add(mod)

lines: list[str] = ["# Phase 2C 删除前核查（只读）", ""]

for group, modules in GROUPS.items():
    lines.append(f"## {group}")
    lines.append("")
    lines.append("| 模块 | 行数 | 导入方（app/scripts/tests/bench/examples） |")
    lines.append("|---|---|---|")
    for mod in modules:
        path = files.get(mod)
        if path is None:
            lines.append(f"| `{mod}` | 不在扫描集 | — |")
            continue
        n = len(texts[path].splitlines())
        imps = sorted(importers.get(mod, ()))
        shown = ", ".join(f"`{i}`" for i in imps) if imps else "**0**"
        lines.append(f"| `{mod}` | {n} | {shown} |")
    lines.append("")

lines.append("## 动态导入 / 字符串引用（importlib、__import__、exec、字符串模块名）")
lines.append("")
dyn_hits: list[str] = []
for path, src in texts.items():
    for needle in ("importlib", "__import__", "exec(", "eval("):
        if needle in src:
            for mod in TARGETS:
                if mod in src or path.stem in src and mod.endswith(path.stem):
                    dyn_hits.append(f"- `{path.relative_to(REPO)}` 含 `{needle}` 且提到 `{mod}`")
lines.extend(sorted(set(dyn_hits)) or ["- 无命中"])
lines.append("")

lines.append("## 文档 / 运维承诺（docs、README、Makefile、pyproject、docker）")
lines.append("")
doc_roots = ["docs", "README.md", "Makefile", "pyproject.toml", "docker", "COMPAT.md", "AGENTS.md"]
doc_hits: list[str] = []
for root in doc_roots:
    target = REPO / root
    files_to_scan = [target] if target.is_file() else sorted(target.rglob("*")) if target.is_dir() else []
    for doc in files_to_scan:
        if not doc.is_file() or doc.suffix not in {"", ".md", ".toml", ".yml", ".yaml", ".py", ".sh"}:
            continue
        try:
            text = doc.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for mod in sorted(TARGETS):
            # 只认完整模块名或仓库内路径形式；不拿裸文件名（store.py / cli.py）当引用。
            mod_path = mod.replace(".", "/") + ".py"
            if mod in text or mod_path in text:
                doc_hits.append(f"- `{doc.relative_to(REPO)}` 提到 `{mod}`")
lines.extend(sorted(set(doc_hits)) or ["- 无命中"])
lines.append("")

OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("written", OUT)
print("targets:", len(TARGETS), "modules scanned:", len(files))
