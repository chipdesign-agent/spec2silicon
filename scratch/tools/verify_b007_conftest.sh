#!/usr/bin/env bash
# 验证 conftest 自愈：docker 覆盖率用例 + 依赖 getcwd 的 unit 文件。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
export EDA_DOCKER_IMAGE=cda-eda:6.9
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression

echo "== ruff（conftest + 两个迁移文件）"
uv tool run --offline ruff check tests/conftest.py \
  tests/integration/test_coverage_real.py \
  tests/integration/test_fifo_simulation.py >"$OUT/b007_ruff3.log" 2>&1
echo "ruff exit=$?"
tail -3 "$OUT/b007_ruff3.log"

echo "== pytest（conftest 自愈，不带探针插件）"
cd / || exit 9
cd "$ROOT" || exit 9
"$PY" -m pytest \
  "tests/integration/test_coverage_real.py::test_docker_coverage_readonly_mounts" \
  tests/unit/test_bench_runner_paths.py \
  tests/unit/test_workflow_v2_workflow.py \
  -q -W error -p no:cacheprovider >"$OUT/b007_conftest.log" 2>&1
echo "pytest exit=$?"
tail -6 "$OUT/b007_conftest.log"
