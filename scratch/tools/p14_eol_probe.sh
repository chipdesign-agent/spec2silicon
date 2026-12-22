#!/usr/bin/env bash
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
git diff --stat -- web/src/api/orfs.ts web/src/api/orfs.test.ts web/src/pages/ImplementationCanvasPage.test.tsx
python3 - <<'PY'
from pathlib import Path

for path in ["web/src/api/orfs.ts", "web/src/api/orfs.test.ts",
             "web/src/pages/ImplementationCanvasPage.test.tsx",
             "web/src/components/orfs/PhysicalDesignView.tsx"]:
    data = Path(path).read_bytes()
    total = data.count(b"\n")
    crlf = data.count(b"\r\n")
    print(f"{path}: lines={total} crlf={crlf} lf_only={total - crlf}")
PY
