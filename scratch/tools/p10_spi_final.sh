#!/usr/bin/env bash
# Phase 10 §10.4-2 收尾取证：把"改测试后"的窗口也用 sha256 前后对括号住，
# 证明 spi_test.py 追加场景之后的复跑期间测试资产零漂移。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
cd "$REPO" || exit 1

FILES=$(ls examples/{apb,async_fifo,axi_lite,spi,uart}/rtl/*.sv \
           examples/{apb,async_fifo,axi_lite,spi,uart}/verification/*.py \
           examples/{apb,async_fifo,axi_lite,spi,uart}/verification_hidden/*.py)

echo "########## 快照 t0 ##########"
sha256sum $FILES > /home/aw/cda-p10-tests-tail0.sha256
wc -l < /home/aw/cda-p10-tests-tail0.sha256

echo "########## spi golden 复跑（当前内容）##########"
timeout 1200 "$PY" scripts/run_ladder.py --design spi --seed 20261112 --repeats 3 --json \
  > out/p10_spi_final.json 2> /tmp/p10_spi_final.err
rc=$?
test -s /tmp/p10_spi_final.err && { echo "-- stderr --"; head -8 /tmp/p10_spi_final.err; }
echo "ladder_exit=$rc (0 = 全 PASS)"
"$PY" scratch/tools/p10_show.py p10_spi_final.json

echo "########## 快照 t1 + 比对 ##########"
sha256sum $FILES > /home/aw/cda-p10-tests-tail1.sha256
if diff -q /home/aw/cda-p10-tests-tail0.sha256 /home/aw/cda-p10-tests-tail1.sha256 >/dev/null; then
  echo "TAIL_CHECKSUMS_IDENTICAL"
else
  echo "TAIL_CHECKSUMS_DIFFER"; diff /home/aw/cda-p10-tests-tail0.sha256 /home/aw/cda-p10-tests-tail1.sha256
fi
sha256sum examples/spi/verification/spi_test.py
