#!/bin/bash
# 取证：Yosys 0.68 stat 在没有 -liberty 时的真实列形态（决定 parse_stat 的面积列合同）。
set -uo pipefail
WORK=$(mktemp -d /tmp/p12-stat-fmt.XXXXXX)
cp /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/examples/fifo/rtl/fifo.sv "$WORK/fifo.sv"
cd "$WORK"
echo "work=$WORK"

echo "=== A) stat 不带 -liberty ==="
docker run --rm -v "$WORK":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'yosys -q -p "read_verilog -sv fifo.sv; synth -top fifo -flatten; stat -top fifo" 2>&1' \
  | sed -n '1,60p'

echo
echo "=== B) stat 带 -liberty（无 liberty 文件时应报错，仅记录报错文本） ==="
docker run --rm -v "$WORK":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'yosys -q -p "read_verilog -sv fifo.sv; synth -top fifo -flatten; stat -top fifo -liberty missing.lib" 2>&1 | tail -5'
echo "exit=$?"
