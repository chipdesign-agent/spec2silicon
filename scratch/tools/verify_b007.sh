#!/usr/bin/env bash
# BLOCKER-007 迁移后的定向验证：ruff + 两个集成文件（真实 Verilator / Docker）。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
export EDA_DOCKER_IMAGE=cda-eda:6.9
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression
mkdir -p "$OUT"

echo "== ruff（两个迁移文件）"
uv tool run --offline ruff check tests/integration/test_coverage_real.py \
  tests/integration/test_fifo_simulation.py >"$OUT/b007_ruff.log" 2>&1
echo "ruff exit=$?"
tail -5 "$OUT/b007_ruff.log"

echo "== pytest：coverage 3 例 + fifo 迁移 2 例"
"$PY" -m pytest tests/integration/test_coverage_real.py \
  "tests/integration/test_fifo_simulation.py::test_host_and_docker_runs_isolate_workspaces" \
  "tests/integration/test_fifo_simulation.py::test_recipe_runs_directly_in_workspace" \
  -q -p no:cacheprovider >"$OUT/b007_tests.log" 2>&1
echo "pytest exit=$?"
tail -25 "$OUT/b007_tests.log"
