#!/usr/bin/env python3
"""Phase 2 Stage A：对 75 个"生产不可达岛"做假阳性排除。

判定维度（任一命中即降级为"疑似假阳性，不得计入可删"）：
  H1 module_has_main      模块自身有 if __name__ == "__main__"（可被 python -m 直接执行）
  H2 string_ref           模块名以字符串形式出现在 app/scripts 的 .py 里（subprocess argv / importlib）
  H3 nonpy_ref            模块名出现在 Makefile / *.mk / *.yml / *.json / *.sh / *.ps1 / .env 里
  H4 doc_ref              模块名出现在 README/PROGRESS/docs/*.md 里（说明是文档承诺的运行路径）
  H5 test_only            仅被 tests/ 导入（真实但只有测试在用）
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
OUT = REPO / "scratch/tools/phase2a_island_triage.md"

ISLANDS = [
    "app.agent", "app.agent.import_guard", "app.agent.input_view", "app.agent.v2",
    "app.api", "app.api.v2", "app.api.v2.store", "app.api.v3",
    "app.canvas", "app.design", "app.design.intake", "app.events",
    "app.k8s", "app.k8s.job_controller", "app.k8s.runtime_adapter",
    "app.models", "app.models.reference.apb_model",
    "app.models.reference.async_fifo_model", "app.models.reference.axi_lite_model",
    "app.models.reference.fifo_model", "app.models.reference.spi_model",
    "app.models.reference.uart_model", "app.models.run_projection",
    "app.observability", "app.persistence.execution_infra_store", "app.protocols",
    "app.registry", "app.runtime", "app.runtime.run_query",
    "app.sandbox", "app.sandbox.cleanup", "app.sandbox.instance", "app.sandbox.leases",
    "app.sandbox.lifecycle", "app.sandbox.orchestrating_executor",
    "app.sandbox.orchestrator", "app.sandbox.recovery", "app.sandbox.runtime_adapter",
    "app.scheduling", "app.security.bootstrap", "app.settings", "app.state",
    "app.storage", "app.tools", "app.tools.eda.asic_impl", "app.tools.eda.cli",
    "app.tools.eda.execution_provider", "app.tools.eda.formal_environment",
    "app.tools.eda.fpga_impl", "app.tools.eda.managed_provider",
    "app.tools.eda.synthesis_commercial", "app.tools.eda.synthesis_profiles",
    "app.tools.eda.tool_adapter", "app.tools.eda.waveform",
    "app.verification.drivers", "app.verification.execution_models",
    "app.verification.execution_service", "app.verification.execution_store",
    "app.verification.packages.apb_cases", "app.verification.packages.apb_model",
    "app.verification.packages.async_fifo_cases", "app.verification.packages.async_fifo_model",
    "app.verification.packages.axi_lite_cases", "app.verification.packages.axi_lite_model",
    "app.verification.packages.collector", "app.verification.packages.drivers",
    "app.verification.packages.fifo_cases", "app.verification.packages.fifo_model",
    "app.verification.packages.spi_cases", "app.verification.packages.spi_model",
    "app.verification.packages.uart_cases", "app.verification.packages.uart_model",
    "app.verification.serial_drivers", "app.workflow", "app.workflow.unified",
]


def mod_to_path(mod: str) -> Path | None:
    p = REPO / (mod.replace(".", "/") + ".py")
    if p.exists():
        return p
    p = REPO / mod.replace(".", "/") / "__init__.py"
    return p if p.exists() else None


def gather() -> tuple[list[Path], list[Path], list[Path]]:
    """用 git ls-files 枚举，避免 drvfs 上遍历 scratch/ 上万个瞬时文件。"""
    import subprocess

    listing = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z"],
        check=True, capture_output=True,
    ).stdout.decode("utf-8").split("\0")
    prod, nonpy, docs = [], [], []
    for rel in listing:
        if not rel:
            continue
        p = REPO / rel
        if not p.exists():
            continue
        if rel.startswith(("scratch/", "artifacts/", "runs/", "out/", ".git/")):
            continue
        if rel.endswith((".pyc", ".png", ".db", ".tar", ".gz", ".svg", ".woff", ".woff2")):
            continue
        if rel.startswith("app/") or rel.startswith("scripts/") or rel.startswith("bench/"):
            if rel.endswith(".py"):
                prod.append(p)
            else:
                nonpy.append(p)
        elif rel.startswith("tests/"):
            continue
        elif rel.endswith((".md", ".txt")) and not rel.startswith(("web/", "examples/")):
            docs.append(p)
        else:
            nonpy.append(p)
    return prod, nonpy, docs


def load(paths: list[Path]) -> list[tuple[str, str]]:
    out = []
    for p in paths:
        try:
            out.append((p.relative_to(REPO).as_posix(), p.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return out


def main() -> int:
    prod_files, nonpy_files, doc_files = gather()
    prod = load(prod_files + list(REPO.glob("tests/**/*.py")))
    tests = load(list(REPO.glob("tests/**/*.py")))
    nonpy = load(nonpy_files)
    docs = load(doc_files)
    print(f"scanned: prod={len(prod)} nonpy={len(nonpy)} docs={len(docs)}", flush=True)

    rows = []
    for mod in ISLANDS:
        short = mod.split(".")[-1]
        mp = mod_to_path(mod)
        h1 = bool(mp and re.search(r'^if __name__ == "__main__"', mp.read_text(encoding="utf-8", errors="replace"), re.M))
        # 只用完整模块名（点分）匹配，避免短名误命中
        pat = re.escape(mod)
        h2 = sorted({f for f, t in prod if re.search(r'["\']' + pat + r'["\']', t) and mod_to_path(mod) != Path(str(REPO / f)) and f.endswith(".py")})
        # 剔除模块自身文件里的 docstring 自述
        selfrel = mp.relative_to(REPO).as_posix() if mp else ""
        h2 = [f for f in h2 if f != selfrel]
        h3 = sorted({f for f, t in nonpy if re.search(r'\b' + pat + r'\b', t)})
        h4 = sorted({f for f, t in docs if re.search(r'\b' + pat + r'\b', t)})
        h5 = sorted({f for f, t in tests if re.search(r'\bfrom ' + pat + r'\b|\bimport ' + pat + r'\b', t)})
        rows.append((mod, h1, h2, h3, h4, h5))

    lines = ["# Phase 2 Stage A -- island false-positive triage", ""]
    lines.append("| module | H1 main | H2 py-string-ref | H3 nonpy-ref | H4 doc-ref | H5 test-import |")
    lines.append("|---|---|---|---|---|---|")
    for mod, h1, h2, h3, h4, h5 in rows:
        sig = "YES" if h1 else "-"
        c2 = len(h2)
        c3 = len(h3)
        c4 = len(h4)
        c5 = len(h5)
        lines.append(f"| `{mod}` | {sig} | {c2} | {c3} | {c4} | {c5} |")
    lines.append("")
    lines.append("## 明细（命中内容）")
    for mod, h1, h2, h3, h4, h5 in rows:
        if not (h2 or h3 or h4):
            continue
        lines.append(f"### `{mod}`")
        if h2:
            lines.append("- H2 py 字符串引用: " + ", ".join(f"`{f}`" for f in h2[:8]))
        if h3:
            lines.append("- H3 非 py 引用: " + ", ".join(f"`{f}`" for f in h3[:8]))
        if h4:
            lines.append("- H4 文档引用: " + ", ".join(f"`{f}`" for f in h4[:8]))
        lines.append("")

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT} ({len(rows)} islands triaged)")
    # 汇总：干净岛（无任何隐性引用）
    clean = [m for m, h1, h2, h3, h4, h5 in rows if not (h1 or h2 or h3 or h4)]
    print(f"clean islands (no hidden refs): {len(clean)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
