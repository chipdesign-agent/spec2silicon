#!/bin/bash
# 取证：全量扫描 backend_report / synth_report 的真实状态，避免 PROGRESS.md 引用错 run。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
~/.venvs/cda/bin/python - <<'PY'
import json
from pathlib import Path

for kind in ("backend_report", "synth_report"):
    print(f"===== {kind} =====")
    rows = []
    for p in Path("artifacts").glob(f"*/{kind}/v*/*.json"):
        try:
            j = json.loads(p.read_text("utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(j, dict):
            continue
        run = p.relative_to(Path("artifacts")).parts[0]
        rows.append((run, str(j.get("status")),
                     str(j.get("reason") or j.get("message") or "")[:70]))
    for row in sorted(rows):
        print("  ", " | ".join(row))
    if not rows:
        print("   （无）")
PY
