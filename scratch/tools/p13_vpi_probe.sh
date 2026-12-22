#!/bin/bash
# P13 取证：cda-eda:6.9 内 cocotb 的 Verilator 配方是否把内部信号暴露给 VPI。
set -uo pipefail
IMG="${1:-cda-eda:6.9}"
echo "===== 镜像 $IMG 内 cocotb Makefile.verilator 的 VPI/public 参数 ====="
docker run --rm --network=none --entrypoint bash "$IMG" -lc '
set -e
MK=$(cocotb-config --makefiles 2>/dev/null || true)
echo "makefiles=$MK"
if [ -n "$MK" ]; then
  grep -n "public\|--vpi\|COMPILE_ARGS\|EXTRA_ARGS" "$MK/simulators/Makefile.verilator" | head -30
fi
echo "---- cocotb 版本 ----"
cocotb-config --version
echo "---- verilator 版本 ----"
verilator --version
' 2>&1 | tail -40
