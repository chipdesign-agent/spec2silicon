#!/bin/bash
# 取证：列出 Phase 12 相关 run 的真实状态与时间，供 PROGRESS.md 准确引用（失败版本保留）。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1
for d in artifacts/run-20261213T12* artifacts/run-20261213T13*; do
  [ -d "$d" ] || continue
  rep=$(ls "$d"/backend_report/v*/*.json "$d"/synth_report/v*/*.json 2>/dev/null | head -1)
  [ -z "$rep" ] && continue
  ~/.venvs/cda/bin/python - "$d" "$rep" <<'PY'
import json
import sys
from pathlib import Path

d, rep = Path(sys.argv[1]), Path(sys.argv[2])
j = json.loads(rep.read_text("utf-8"))
print(f"{d.name}  {rep.parent.parent.name:14s} "
      f"created={j.get('created_at') or ''} status={j.get('status')} "
      f"reason={str(j.get('reason'))[:70]}")
PY
done
