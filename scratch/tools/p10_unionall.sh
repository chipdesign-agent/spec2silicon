#!/usr/bin/env bash
# Phase 10 §10.4-3：五组并集覆盖率一次性落盘（容器内路径相对 /repo，故带 scratch/ 前缀）。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO"
run() {
  echo "########## $1"
  bash scratch/tools/p10_union.sh "$1" "scratch/$2" "scratch/$3" \
    | grep -E '^#|Coverage Summary|line |toggle |branch |====='
  echo "union_rc=${PIPESTATUS[0]}"
}
run async_fifo run-20261213T100530Z-26b8933f298f4556907c4857ac3353d5 run-20261213T101119Z-a7406c1d70d94804b2a5d009dd60ca64
run apb        run-20261213T101024Z-8408dd28cfcc4ae39709318436ef9239 run-20261213T101155Z-74d85e95dafb4ea091ed29141da67dd7
run uart       run-20261213T100909Z-ab773b4221ac4580bc96753ab96d9371 run-20261213T101232Z-81e1c6acc2c148c68e41e4f53956b2e3
run spi        run-20261213T101750Z-5f071d120d124ecb935f2398a26b2537 run-20261213T101315Z-31beddf985aa4c19915ce26ba6dbaecb
run axi_lite   run-20261213T100947Z-9821e7a8939d47abb09582a966294bb2 run-20261213T101357Z-31e9c4324df8477bbe0ed81a22974693
