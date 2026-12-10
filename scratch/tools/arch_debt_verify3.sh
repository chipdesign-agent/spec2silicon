#!/usr/bin/env bash
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
export LC_ALL=C.UTF-8

echo "===== which app object is served ====="
ls app/main.py 2>/dev/null || echo "app/main.py ABSENT"
grep -nE "^from app|^import app|create_.*app|uvicorn.run|app =" scripts/serve_web.py | head -20
echo "--- serve_api.py (v1/v2 entrypoint?)"
grep -nE "^from app|create_.*app|uvicorn.run" scripts/serve_api.py 2>/dev/null | head -10
echo "--- Makefile run targets"
grep -nE "serve_web|serve_api|uvicorn|run-backend|backend:" Makefile | head -12
echo "--- docker compose command"
grep -nE "command:|entrypoint:|serve_|uvicorn" docker/app/*.y*ml docker/Dockerfile 2>/dev/null | head -10

echo
echo "===== failure_window: who writes what shape ====="
echo "--- app/tools/eda/failure_window.py head"
sed -n '1,60p' app/tools/eda/failure_window.py
echo "--- CycleBench.check emits:"
sed -n '64,130p' app/verification/packages/drivers.py | grep -nE "schema|failure|window|return|dict|cycle" | head -20
