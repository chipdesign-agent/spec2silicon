#!/usr/bin/env bash
# 重复实验：A 组不复位（期望失败）→ B 组复位（期望通过），各跑一次。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
export EDA_DOCKER_IMAGE=cda-eda:6.9
export PYTHONPATH=scratch/tools
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression
TARGETS=(
  "tests/integration/test_coverage_real.py::test_docker_coverage_readonly_mounts"
  "tests/unit/test_bench_runner_paths.py"
)

echo "== A 组：仅探测（无自愈）"
cd / || exit 9
cd "$ROOT" || exit 9
"$PY" -m pytest "${TARGETS[@]}" -q -W error -p no:cacheprovider -p cwdprobe >"$OUT/b007_rep_a.log" 2>&1
echo "A exit=$?"
grep -o '\[CWDPROBE\] first_bad=[^ ]*' "$OUT/b007_rep_a.log" | head -2
tail -4 "$OUT/b007_rep_a.log"

echo "== B 组：探测 + chdir 自愈"
cd / || exit 9
cd "$ROOT" || exit 9
"$PY" -m pytest "${TARGETS[@]}" -q -W error -p no:cacheprovider -p cwdheal >"$OUT/b007_rep_b.log" 2>&1
echo "B exit=$?"
grep -n 'CWDHEAL' "$OUT/b007_rep_b.log" | head -6
tail -4 "$OUT/b007_rep_b.log"
