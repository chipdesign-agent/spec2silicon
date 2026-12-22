#!/bin/bash
# P13 取证：在 cda-eda:6.9 内真实编译 fifo 并探测内部信号 VPI 可见性。
# 只读挂载仓库；工作目录用 scratch/p13_vpi（可写）。不触碰任何生产资产。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
IMG="${1:-cda-eda:6.9}"
cd "$REPO" || exit 1

docker run --rm --network=none \
  -v "$REPO:/repo:ro" \
  -v "$REPO/scratch/p13_vpi:/work" \
  -w /work \
  --entrypoint bash "$IMG" -lc '
set -uo pipefail
echo "---- 工具版本 ----"
cocotb-config --version
verilator --version
echo "---- 配方里的 public/VPI 参数 ----"
MK=$(cocotb-config --makefiles)
grep -n "public\|--vpi" "$MK/simulators/Makefile.verilator" | head -20
echo "---- 运行探测 ----"
export PYTHONPATH=/work:/repo
make SIM=verilator 2>&1 | grep -E "PROBE|error|Error|ERROR|tests=|failures" | head -40
echo "---- results.xml ----"
cat results.xml 2>/dev/null | head -20
' 2>&1 | tail -60
