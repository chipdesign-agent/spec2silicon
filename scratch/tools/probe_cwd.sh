#!/usr/bin/env bash
# 诊断：CWD 在 e2e+integration 之后是否失效（BLOCKER-007 遗留 3 例）。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
export EDA_DOCKER_IMAGE=cda-eda:6.9
export PYTHONPATH=scratch/tools
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression
mkdir -p "$OUT"

"$PY" -m pytest tests/e2e tests/integration tests/unit/test_bench_runner_paths.py \
  -q -W error -p no:cacheprovider -p cwdprobe >"$OUT/b007_cwdprobe.log" 2>&1
echo "pytest exit=$?"
grep -n 'CWDPROBE' "$OUT/b007_cwdprobe.log" | head -5
echo "---- tail"
tail -25 "$OUT/b007_cwdprobe.log"
