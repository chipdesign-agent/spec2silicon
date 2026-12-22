#!/usr/bin/env bash
# Phase 10 §10.4-3 补跑基线（红线 8：改动测试资产后必须重跑受影响基线）。
# 影响面 = spi 的 golden 回归 + 两个注入 bug 样本 + 各设计 visible/hidden 合并覆盖率。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
cd "$REPO" || exit 1
echo "########## spi golden 复跑 ##########"
timeout 900 "$PY" scripts/run_ladder.py --design spi --seed 20261112 --repeats 3 --json \
  > out/p10_spi_recheck.json 2> /tmp/p10_spi_recheck.err
rc=$?
test -s /tmp/p10_spi_recheck.err && { echo "-- stderr --"; head -8 /tmp/p10_spi_recheck.err; }
echo "ladder_exit=$rc (0 = 全 PASS)"
"$PY" scratch/tools/p10_show.py p10_spi_recheck.json
echo "########## spi bug 样本复跑（必须仍真失败）##########"
for bug in bit_order early_done; do
  bash scratch/tools/p10_bug.sh spi "$bug" -aftertest
done
echo "########## 各级 visible+hidden 合并覆盖率（verilator_coverage 原生合并）##########"
declare -A PAIRS=(
  [async_fifo]="scratch/run-20261213T100530Z-26b8933f298f4556907c4857ac3353d5 scratch/run-20261213T101119Z-a7406c1d70d94804b2a5d009dd60ca64"
  [apb]="scratch/run-20261213T101024Z-8408dd28cfcc4ae39709318436ef9239 scratch/run-20261213T101155Z-74d85e95dafb4ea091ed29141da67dd7"
  [uart]="scratch/run-20261213T100609Z-4d966586f3f14b2dab21b4cb384df08f scratch/run-20261213T101232Z-81e1c6acc2c148c68e41e4f53956b2e3"
  [spi]="scratch/run-20261213T101750Z-5f071d120d124ecb935f2398a26b2537 scratch/run-20261213T101315Z-31beddf985aa4c19915ce26ba6dbaecb"
  [axi_lite]="scratch/run-20261213T100947Z-9821e7a8939d47abb09582a966294bb2 scratch/run-20261213T101357Z-31e9c4324df8477bbe0ed81a22974693"
)
for d in async_fifo apb uart spi axi_lite; do
  set -- ${PAIRS[$d]}
  echo "----- $d -----"
  bash scratch/tools/p10_covmerge.sh "$d" "$1" "$2" 2>&1 \
    | sed -n '/native merged summary/,/expr/p'
done
