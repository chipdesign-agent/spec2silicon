#!/usr/bin/env bash
# BLOCKER-006 对照续跑：补齐中断后剩余的 6 个缺陷样本（Docker 隔离，cda-eda:6.9）。
set -uo pipefail
ROOT=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$ROOT" || exit 9
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
PY="$HOME/.venvs/cda/bin/python"
OUT="scratch/docker-compare"
mkdir -p "$OUT"

run() {
  local name="$1"
  shift
  cd "$ROOT" || return 9
  "$PY" scripts/run_ladder.py "$@" >"$OUT/$name.log" 2>&1
  local code=$?
  echo "### $name exit=$code"
  sed -n '3,9p' "$OUT/$name.log"
  sleep 2
}

run neg-uart-ignore_parity --design uart --test-id visible \
  --rtl uart=bugs/ignore_parity.sv --seed 20261112 --repeats 3
run neg-uart-short_bit --design uart --test-id visible \
  --rtl uart=bugs/short_bit.sv --seed 20261112 --repeats 3
run neg-spi-bit_order --design spi --test-id visible \
  --rtl spi=bugs/bit_order.sv --seed 20261112 --repeats 3
run neg-spi-early_done --design spi --test-id visible \
  --rtl spi=bugs/early_done.sv --seed 20261112 --repeats 3
run neg-axi_lite-coupled_aw --design axi_lite --test-id visible \
  --rtl axi_lite=bugs/coupled_aw.sv --seed 20261112 --repeats 3
run neg-axi_lite-drop_response --design axi_lite --test-id visible \
  --rtl axi_lite=bugs/drop_response.sv --seed 20261112 --repeats 3

echo "ALL DONE"
