#!/usr/bin/env python3
"""P14-a 清理执行器（显式目标，不用通配符删除未知目录）。

只处理两类明确认定的中间生成物：

1. ``scratch/chrome-*``：浏览器自动化留下的临时 profile 目录。PROGRESS.md 早就把它们
   列为"最大的可删单项"，且需要的截图已归档到 ``artifacts/``；本轮实测 chrome 进程数 0。
2. ``scratch/p13_vpi/sim_build``：Verilator 编译缓存。台账引用的是同级的
   ``results.xml``（真实取证文件），编译产物本身可重新生成。

运行目录（``scratch/run-*``）不在这里删：它们受 ``docs/scratch-retention.md`` 的
7 天保留 + 逐项 ``--run-id`` 约束，必须走 ``app.runtime.workspace.clean_scratch``。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = ROOT / "scratch"


def tree_bytes(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def tree_files(path: Path) -> int:
    return sum(1 for _ in path.rglob("*") if _.is_file())


def main() -> int:
    if not SCRATCH.exists():
        print(f"missing scratch: {SCRATCH}", file=sys.stderr)
        return 1

    targets: list[Path] = sorted(
        p for p in SCRATCH.iterdir() if p.is_dir() and p.name.startswith("chrome-")
    )
    vpi_build = SCRATCH / "p13_vpi" / "sim_build"
    if vpi_build.is_dir():
        targets.append(vpi_build)

    total_bytes = 0
    total_files = 0
    for target in targets:
        size = tree_bytes(target)
        count = tree_files(target)
        shutil.rmtree(target)
        total_bytes += size
        total_files += count
        print(f"removed {target.relative_to(ROOT)}: {size / 1048576:.2f} MiB / {count} files")

    print(f"TOTAL: {total_bytes / 1048576:.2f} MiB / {total_files} files removed")
    probe = SCRATCH / "p13_vpi" / "results.xml"
    print(f"evidence kept: {probe.relative_to(ROOT)} exists={probe.exists()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
