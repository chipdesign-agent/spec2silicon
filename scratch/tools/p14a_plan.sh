#!/usr/bin/env bash
# P14-a 清理计划：文档引用感知的候选枚举（只列不删）。
# 被 PROGRESS.md / COMPAT.md / ACCEPTANCE_REPORT.md / BLOCKERS.md / docs/**.md 指名的
# scratch 路径一律保留——它们是台账引用的原始证据。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
python3 - <<'PY'
from pathlib import Path
import re

root = Path(".")
docs = [root / "PROGRESS.md", root / "COMPAT.md", root / "ACCEPTANCE_REPORT.md",
        root / "BLOCKERS.md"] + sorted((root / "docs").rglob("*.md"))
blob = ""
for doc in docs:
    if doc.exists():
        blob += doc.read_text(encoding="utf-8", errors="replace")

# 台账也可能指名运行目录：把 regression.db 与归档 SQL 当字节流一起纳入引用判断。
ledger = b""
for aux in sorted((root / "runs").rglob("*")) + sorted((root / "runs").glob("*.sql")):
    if aux.is_file() and aux.suffix in {".db", ".sqlite", ".sql"}:
        ledger += aux.read_bytes()
blob += ledger.decode("utf-8", errors="replace")

scratch = root / "scratch"
runs = sorted(p for p in scratch.iterdir() if p.is_dir() and p.name.startswith("run-"))
chromes = sorted(p for p in scratch.iterdir() if p.is_dir() and p.name.startswith("chrome-"))


def size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


keep, drop = [], []
for p in runs:
    (keep if p.name in blob else drop).append(p)

print(f"引用文档合计 {len(blob)} 字符 / {len(docs)} 个文件")
print(f"scratch/run-* 共 {len(runs)} 个：被文档指名保留 {len(keep)}，可清理 {len(drop)}")
for p in keep:
    print(f"  KEEP  {p.name}")

if drop:
    total = 0
    for p in drop:
        total += size(p)
    print(f"可清理 run-* 体积：{total / 1048576:.2f} MiB")

chrome_total = sum(size(p) for p in chromes)
print(f"scratch/chrome-* 共 {len(chromes)} 个目录：{chrome_total / 1048576:.2f} MiB"
      f"（引用文档命中：{sum(1 for p in chromes if p.name in blob)}）")

sim = sorted(p for p in scratch.rglob("sim_build") if p.is_dir())
print(f"scratch 下 sim_build 目录 {len(sim)} 个：{sum(size(p) for p in sim) / 1048576:.2f} MiB")
for p in sim[:10]:
    print(f"  {p}")

out = scratch / "tools" / "p14a_delete_list.txt"
out.write_text("".join(f"{p}\n" for p in drop + chromes), encoding="utf-8")
print(f"候选清单已写入 {out}（{len(drop) + len(chromes)} 行）")
PY
