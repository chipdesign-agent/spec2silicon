#!/usr/bin/env bash
# 自愈验证：docker 覆盖率用例之后，CWD 失效能否用 chdir 修复。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
export EDA_DOCKER_IMAGE=cda-eda:6.9
export PYTHONPATH=scratch/tools
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression

"$PY" -m pytest \
  "tests/integration/test_coverage_real.py::test_docker_coverage_readonly_mounts" \
  tests/unit/test_bench_runner_paths.py \
  -q -W error -p no:cacheprovider -p cwdheal >"$OUT/b007_heal_docker.log" 2>&1
echo "pytest exit=$?"
grep -n 'CWDHEAL' "$OUT/b007_heal_docker.log" | head -8
tail -8 "$OUT/b007_heal_docker.log"
