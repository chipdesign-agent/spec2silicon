#!/usr/bin/env bash
# BLOCKER-006 对照：同一批资产在 Docker 隔离模式（cda-eda:6.9）下复跑。
# 与宿主可信模式批次（isolation.effective=none）一一对应：5 个设计正向 + 8 个缺陷样本。
# 不加 --trusted：Docker 模式下保持 fail-closed（拒绝降级）。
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
  # drvfs 在密集 I/O 后偶发 getcwd() 失败（FileNotFoundError: 'scripts'），每次重新定位
  cd "$ROOT" || return 9
  "$PY" scripts/run_ladder.py "$@" >"$OUT/$name.log" 2>&1
  local code=$?
  echo "### $name exit=$code"
  sed -n '3,9p' "$OUT/$name.log"
  sleep 2
}

for design in async_fifo apb uart spi axi_lite; do
  run "pos-$design" --design "$design" --seed 20261112 --repeats 3
done

run neg-apb-ignore_strobe --design apb --test-id visible \
  --rtl apb=bugs/ignore_strobe.sv --seed 20261112 --repeats 3
run neg-apb-no_wait --design apb --test-id visible \
  --rtl apb=bugs/no_wait.sv --seed 20261112 --repeats 3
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
