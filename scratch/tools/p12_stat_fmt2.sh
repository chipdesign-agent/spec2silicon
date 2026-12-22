#!/bin/bash
# 取证 v2：Yosys 0.68 不带 -liberty 的 stat 真实列形态（-q 会吞掉 stat 输出，故去掉）。
set -uo pipefail
WORK=$(mktemp -d /tmp/p12-stat-fmt2.XXXXXX)
cp /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/examples/fifo/rtl/fifo.sv "$WORK/fifo.sv"
cd "$WORK"
echo "work=$WORK"

echo "=== stat -top fifo（无 -liberty） ==="
docker run --rm -v "$WORK":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'yosys -p "read_verilog -sv fifo.sv; synth -top fifo -flatten; stat -top fifo" > full.log 2>&1; awk "/Printing statistics/{f=1} f" full.log | tail -40'
echo "rc=$?"
