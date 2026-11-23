"""只读打印某个 v2 run 的 errors / history / status（部署验收用）。

用法：python scratch/tools/show_run.py <base_url> <run_id>
"""
from __future__ import annotations

import json
import sys
import urllib.request


def main() -> int:
    base = sys.argv[1].rstrip("/")
    run_id = sys.argv[2]
    with urllib.request.urlopen(f"{base}/v2/runs/{run_id}", timeout=10) as response:
        detail = json.load(response)
    print("status:", detail["status"])
    print("counts:", json.dumps(detail.get("counts"), ensure_ascii=False))
    print("report_artifact:", json.dumps(detail.get("report_artifact"), ensure_ascii=False))
    print("errors:")
    for item in detail.get("errors", []):
        print("  -", json.dumps(item, ensure_ascii=False, indent=2))
    print("history:")
    for line in detail.get("history", []):
        print("  ", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
