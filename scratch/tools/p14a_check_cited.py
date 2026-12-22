#!/usr/bin/env python3
"""复查：台账正文指名的 scratch/run-* 是否全部仍在（清理不得伤及引用目标）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p14a_runs_batch import all_run_dirs, cited_from_docs  # noqa: E402


def main() -> int:
    present = {p.name for p in all_run_dirs()}
    cited = cited_from_docs()
    still = sorted(cited & present)
    print(f"台账正文出现过的 run-* 名字 {len(cited)} 个")
    print(f"其中当前仍在 scratch/ 下 {len(still)} 个（清理前基线为 82）")
    print(f"剩余 scratch/run-* 目录 {len(present)} 个")
    ok = len(still) >= 82
    print("RESULT:", "ALL-CITED-PRESENT" if ok else f"ONLY {len(still)} < 82，需核对")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
