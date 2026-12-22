#!/usr/bin/env python3
"""P14-a 运行目录清理：走项目自己的白名单，且逐项点名，禁止全量隐式删除。

`docs/scratch-retention.md` 的两条硬约束在这里都保留：

1. 候选只由 :func:`app.runtime.workspace.cleanup_candidates` 给出（要求已结束、
   带受管标记、非 ``KEEP``、无符号链接、默认已过期 7 天），不自己拼 glob。
2. 删除必须逐项传 ``run_ids`` 给 :func:`app.runtime.workspace.clean_scratch`。

额外加一层本项目台账的引用保护：被 ``PROGRESS.md`` / ``COMPAT.md`` /
``ACCEPTANCE_REPORT.md`` / ``BLOCKERS.md`` / ``docs/**`` / ``runs/*.db|*.sql``
正文指名的运行目录一律保留，哪怕它已经过了保留期——那些是记账引用的原始证据。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.runtime.workspace import clean_scratch, cleanup_candidates  # noqa: E402


def _mentioned() -> set[str]:
    """台账里 run- 名往往夹在路径/表格中，不做分词而是直接枚举目录名做包含判断。"""
    scratch = ROOT / "scratch"
    names = {p.name for p in scratch.iterdir() if p.is_dir() and p.name.startswith("run-")}
    blob = ""
    for doc in [ROOT / "PROGRESS.md", ROOT / "COMPAT.md", ROOT / "ACCEPTANCE_REPORT.md",
                ROOT / "BLOCKERS.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        if doc.exists():
            blob += doc.read_text(encoding="utf-8", errors="replace")
    runs = ROOT / "runs"
    if runs.exists():
        for aux in runs.rglob("*"):
            if aux.is_file() and aux.suffix in {".db", ".sqlite", ".sql"}:
                blob += aux.read_bytes().decode("utf-8", errors="replace")
    return {name for name in names if name in blob}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--older-days", type=float, default=7.0)
    parser.add_argument("--apply", action="store_true", help="真正删除；缺省只列清单")
    parser.add_argument("--batch", type=int, default=200, help="每批逐项删除的个数")
    parser.add_argument("--list-out", type=Path,
                        default=ROOT / "scratch" / "tools" / "p14a_expired_run_ids.txt")
    args = parser.parse_args()

    protected = _mentioned()
    candidates = cleanup_candidates(older_days=args.older_days)
    ids = [str(item["run_id"]) for item in candidates]
    keep = [run_id for run_id in ids if run_id in protected]
    drop = [run_id for run_id in ids if run_id not in protected]
    print(f"到期候选 {len(ids)} 个，其中被台账指名保留 {len(keep)} 个，可清理 {len(drop)} 个")
    args.list_out.write_text("".join(f"{run_id}\n" for run_id in drop), encoding="utf-8")
    print(f"候选清单已写入 {args.list_out}")

    if not args.apply:
        print("DRY-PLAN：未删除任何目录；确认后加 --apply")
        return 0

    removed_total = 0
    for start in range(0, len(drop), args.batch):
        batch = drop[start:start + args.batch]
        chosen = clean_scratch(run_ids=batch, older_days=args.older_days, dry_run=False)
        removed_total += len(chosen)
        print(f"batch {start // args.batch + 1}: 已删除 {len(chosen)} 个（累计 {removed_total}）")
    print(f"TOTAL removed: {removed_total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
