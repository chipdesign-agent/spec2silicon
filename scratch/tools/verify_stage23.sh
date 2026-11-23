#!/usr/bin/env bash
# verify 的 strict 阶段因 8 个既有失败中止，这里补跑剩余两个阶段，
# 并把 3 个 getcwd 失败用例隔离复跑（判断是否环境瞬时问题）。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export PATH="$HOME/.local/bin:$PATH"
export EDA_DOCKER_IMAGE=cda-eda:6.9
MAKE="$HOME/.local/eda/bin/make"
PY="$HOME/.venvs/cda/bin/python"
OUT=scratch/regression
mkdir -p "$OUT"

echo "== 隔离复跑：test_bench_runner_paths + test_workflow_v2_workflow"
"$PY" -m pytest tests/unit/test_bench_runner_paths.py tests/unit/test_workflow_v2_workflow.py \
  -q -p no:cacheprovider >"$OUT/getcwd_retry.log" 2>&1
echo "getcwd_retry exit=$?"
tail -3 "$OUT/getcwd_retry.log"

echo "== make fifo（阶段 2：真实 FIFO 仿真，期望 7 个用例）"
"$MAKE" fifo PYTHON="$PY" >"$OUT/fifo.log" 2>&1
echo "fifo exit=$?"
tail -6 "$OUT/fifo.log"

echo "== make p55-gate（阶段 3：Phase 5.5 门禁，replay 基准）"
"$MAKE" p55-gate PYTHON="$PY" >"$OUT/p55.log" 2>&1
echo "p55 exit=$?"
tail -15 "$OUT/p55.log"
