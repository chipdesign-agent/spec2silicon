#!/usr/bin/env bash
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
echo "=== make / gmake ==="
command -v make gmake 2>/dev/null || echo "NO_MAKE"
echo "=== pytest / ruff / uv ==="
"$PY" - <<'PYEOF'
import importlib.util as u
for m in ("pytest", "ruff", "langgraph", "langchain"):
    print(m, bool(u.find_spec(m)))
PYEOF
command -v uv 2>/dev/null || echo "NO_UV"
echo "=== scripts present ==="
ls "$ROOT/scripts/verify.py" "$ROOT/scripts/run_fifo_sim.py" "$ROOT/scripts/p55_gate.py" 2>/dev/null
echo "=== uv tool ruff cache ==="
uv tool run --offline ruff --version 2>&1 | head -2 || echo "RUFF_UV_FAIL"
echo "DONE"
