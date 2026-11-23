#!/usr/bin/env bash
# B 组重复：确认自愈插件是否真的触发（sessionfinish 打印计数）。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
export EDA_DOCKER_IMAGE=cda-eda:6.9
export PYTHONPATH=scratch/tools
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression

cd / || exit 9
cd "$ROOT" || exit 9
"$PY" -m pytest \
  "tests/integration/test_coverage_real.py::test_docker_coverage_readonly_mounts" \
  tests/unit/test_bench_runner_paths.py \
  -q -W error -p no:cacheprovider -p cwdheal >"$OUT/b007_heal_count.log" 2>&1
echo "exit=$?"
grep -n 'CWDHEAL' "$OUT/b007_heal_count.log" | head -8
tail -4 "$OUT/b007_heal_count.log"
