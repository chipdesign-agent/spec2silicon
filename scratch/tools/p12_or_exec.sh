#!/bin/bash
# 取证：openroad_execution.json 的真实结构与关键字段。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
RUN=$(~/.venvs/cda/bin/python -c \
  "import json;print(json.load(open('out/p12_backend.json'))['run_id'])")
A="$REPO/artifacts/$RUN"
ls -la "$A"/openroad_execution/v0001/
~/.venvs/cda/bin/python - "$A" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
for p in sorted((root / "openroad_execution" / "v0001").glob("*.json")):
    d = json.loads(p.read_text("utf-8"))
    print("file:", p.name, "top keys:", sorted(d)[:20])
    for key in ("command_key", "exit_code", "timed_out", "duration_s", "stdout_truncated"):
        print(f"  {key} =", d.get(key))
    argv = d.get("argv") or []
    print("  tail argv =", argv[-8:])
    out = str(d.get("stdout") or "")
    print("  stdout len =", len(out))
    hits = [ln for ln in out.splitlines() if "Design area" in ln or "Number of violations" in ln]
    for ln in hits[-3:]:
        print("  |", ln)
PY
