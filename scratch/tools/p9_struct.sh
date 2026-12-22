#!/usr/bin/env bash
# Phase 9 记账取证：先看 JSON 顶层结构，再抽计数。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
cd "$REPO" || exit 1
"$PY" - <<'PY'
import json
from pathlib import Path
for name in ("p9_formal_fifo_all", "p9_mutant_formal", "p9_probe_environment", "p9_compat_register"):
    raw = Path("out") / f"{name}.json"
    if not raw.exists():
        print(name, "MISSING")
        continue
    d = json.loads(raw.read_text(encoding="utf-8"))
    print("==", name, type(d).__name__, raw.stat().st_size)
    if isinstance(d, dict):
        for k, v in d.items():
            print("   ", k, type(v).__name__, (len(v) if isinstance(v, (list, dict, str)) else v))
    elif isinstance(d, list) and d:
        print("    [0] keys:", sorted(d[0]) if isinstance(d[0], dict) else d[0])
PY
