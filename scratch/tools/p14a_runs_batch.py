#!/usr/bin/env python3
"""P14-a 运行目录清理（可见进度 + 逐个容错版）。

为什么不用 `cleanup_candidates()`：它会枚举 `scratch` 下**每一个**子目录并逐个读
meta/结束标记/KEEP/符号链接，在 /mnt/c（drvfs 9p）上是 20–30 分钟级，正是上一版
`p14a_runs_clean.py` 卡住 33 分钟的原因。

本版做法：
1. 候选只按目录 mtime 粗筛（一次 iterdir + stat，O(n) 且无递归）；
2. 真正的判定仍然交给受管入口 :func:`app.runtime.workspace.clean_scratch`——它对每个
   run_id 复核"受管 kind + 已结束 + 无 KEEP + 非符号链接 + 过保留期"，不合格直接抛
   ConfigurationError，我们逐个捕获并记为 skip，因此不存在绕过保留策略；
3. 每 25 个打一行进度（flush），结尾给 df 差值。

用法::

    python scratch/tools/p14a_runs_batch.py                  # 只看清单和耗时
    python scratch/tools/p14a_runs_batch.py --limit 50 --apply
    python scratch/tools/p14a_runs_batch.py --apply
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.runtime.workspace import clean_scratch  # noqa: E402

RUN_RE = re.compile(r"run-[0-9A-Za-z][0-9A-Za-z._\-]*")
LOG_EVERY = 25


def log(message: str) -> None:
    print(f"{datetime.now(UTC).strftime('%H:%M:%S')} {message}", flush=True)


def df_avail() -> str:
    try:
        out = subprocess.run(  # noqa: S603, PLW1510
            ["df", "-h", "/mnt/c"], capture_output=True, text=True, check=False
        ).stdout
        return out.strip().splitlines()[-1] if out.strip() else "n/a"
    except OSError as exc:
        return f"error: {exc}"


def all_run_dirs() -> list[Path]:
    return sorted(
        p for p in (ROOT / "scratch").iterdir() if p.is_dir() and p.name.startswith("run-")
    )


def cited_from_docs() -> set[str]:
    """台账正文里出现过的 run-* 名字（不预先与磁盘求交，便于清理后复查是否误删）。"""
    blob: list[str] = []
    for doc in [ROOT / "PROGRESS.md", ROOT / "COMPAT.md", ROOT / "ACCEPTANCE_REPORT.md",
                ROOT / "BLOCKERS.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        if doc.exists():
            blob.append(doc.read_text(encoding="utf-8", errors="replace"))
    runs = ROOT / "runs"
    if runs.exists():
        for aux in runs.rglob("*"):
            if aux.is_file() and aux.suffix in {".db", ".sqlite", ".sql"}:
                blob.append(aux.read_bytes().decode("utf-8", errors="replace"))
    cited = set()
    for text in blob:
        cited.update(m.group(0) for m in RUN_RE.finditer(text))
    return cited


def protected_names(names: set[str]) -> set[str]:
    """台账正文指名且确实存在的运行目录，一律保留。用正则抽名字再求交集，
    避免对 2 MB 文本做 7,600 次子串扫描。"""
    return cited_from_docs() & names


def expired_names(days: float) -> list[str]:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    out = []
    for path in (ROOT / "scratch").iterdir():
        if not path.is_dir() or not path.name.startswith("run-"):
            continue
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        except OSError:
            continue
        if mtime < cutoff:
            out.append(path.name)
    return sorted(out)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--older-days", type=float, default=7.0)
    parser.add_argument("--limit", type=int, default=0, help="本次最多处理多少个（0=不限）")
    parser.add_argument("--workers", type=int, default=1, help="并发删除的线程数（每个 run_id 独立加租约）")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    t0 = time.monotonic()
    paths = all_run_dirs()
    names = {p.name for p in paths}
    log(f"scratch/run-* 共 {len(paths)} 个（{time.monotonic() - t0:.1f}s）")

    t1 = time.monotonic()
    guard = protected_names(names)
    log(f"台账正文指名保留 {len(guard)} 个（{time.monotonic() - t1:.1f}s）")

    t2 = time.monotonic()
    rows = [name for name in expired_names(args.older_days) if name not in guard]
    log(f"过 {args.older_days:g} 天且未被指名 {len(rows)} 个（{time.monotonic() - t2:.1f}s）")

    if args.limit:
        rows = rows[: args.limit]
        log(f"按 --limit 截断到 {len(rows)} 个")

    if not args.apply:
        for name in rows[:10]:
            log(f"  候选示例 {name}")
        log("DRY-PLAN：未删除任何目录；确认后加 --apply")
        return 0

    log(f"df before: {df_avail()}")
    removed = 0
    skipped: list[tuple[str, str]] = []
    done = 0
    lock = threading.Lock()

    def one(name: str) -> None:
        nonlocal removed, done
        try:
            clean_scratch(run_ids=[name], older_days=args.older_days, dry_run=False)
            outcome = "removed"
            reason = ""
        except Exception as exc:  # noqa: BLE001 —— 单个不合格不得中断整轮
            outcome = "skipped"
            reason = f"{type(exc).__name__}: {exc}"
        with lock:
            if outcome == "removed":
                removed += 1
            else:
                skipped.append((name, reason))
            done += 1
            if done % LOG_EVERY == 0 or done == len(rows):
                log(f"  {done}/{len(rows)} 处理完，removed={removed} skipped={len(skipped)}"
                    f"（{time.monotonic() - t3:.1f}s）")

    t3 = time.monotonic()
    workers = max(1, args.workers)
    if workers == 1:
        for name in rows:
            one(name)
    else:
        log(f"并发 {workers} 线程")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(one, rows))
    log(f"df after : {df_avail()}")
    log(f"TOTAL: removed={removed} skipped={len(skipped)}"
        f" 耗时 {time.monotonic() - t3:.1f}s")
    for name, reason in skipped[:10]:
        log(f"  skip {name}: {reason}")
    if len(skipped) > 10:
        log(f"  ... 其余 {len(skipped) - 10} 个 skip 原因同类")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
