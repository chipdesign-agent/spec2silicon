#!/usr/bin/env bash
# 因果实验：docker 覆盖率用例之后，进程 CWD 是否立刻失效。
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
  -q -W error -p no:cacheprovider -p cwdprobe >"$OUT/b007_cause_docker.log" 2>&1
echo "pytest exit=$?"
grep -n 'CWDPROBE' "$OUT/b007_cause_docker.log" | head -5
tail -12 "$OUT/b007_cause_docker.log"
