#!/usr/bin/env bash
# 只量与本轮清理相关的目录（跳过 .venv，drvfs 上遍历它太慢）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== 目标目录 ==="
du -sh scratch out runs web/dist .ruff_cache .pytest_cache 2>/dev/null
echo "=== scratch 顶层（含子目录数） ==="
ls -1 scratch | sed 's/$/\//' | head -0
python3 - <<'PY'
from pathlib import Path

root = Path("scratch")
rows = []
for entry in sorted(root.iterdir()):
    if entry.is_dir():
        files = sum(1 for _ in entry.rglob("*") if _.is_file())
        size = sum(_.stat().st_size for _ in entry.rglob("*") if _.is_file())
        rows.append((size, files, entry.name + "/"))
    else:
        rows.append((entry.stat().st_size, 1, entry.name))
rows.sort(reverse=True)
print(f"{'MiB':>9}  files  name")
for size, files, name in rows[:18]:
    print(f"{size / 1048576:9.2f}  {files:6d}  {name}")
print(f"TOTAL scratch: {sum(r[0] for r in rows) / 1048576:.2f} MiB / {sum(r[1] for r in rows)} files")
PY
echo "=== scratch/run-* 计数 ==="
ls -d scratch/run-* 2>/dev/null | wc -l
