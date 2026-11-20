"""持久化维护入口：默认 dry-run，实际操作必须显式给出每个 run_id。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.errors import ChipDesignError
from app.runtime.workspace import clean_scratch


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--run-id", action="append", default=[])
    parser.add_argument("--older-days", type=float, default=7)
    args = parser.parse_args()
    try:
        entries = clean_scratch(run_ids=args.run_id, older_days=args.older_days, dry_run=not args.apply)
    except ChipDesignError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps({"dry_run": not args.apply, "entries": entries}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
