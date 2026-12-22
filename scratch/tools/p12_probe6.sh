#!/bin/bash
# Phase 12 探测第 6 步：工具版本原样输出 + GDS 导出能力 + PDK 配置来源（只读）。
set -u
docker run --rm --network=none --entrypoint sh openroad/orfs:latest -c '
O=/OpenROAD-flow-scripts/tools/install/OpenROAD/bin/openroad
Y=/OpenROAD-flow-scripts/tools/install/yosys/bin/yosys
echo "=== yosys -V ==="; "$Y" -V 2>&1 | head -3
echo "=== openroad -version ==="; "$O" -version 2>&1 | head -3
echo "=== openroad 内建 GDS/DEF 相关命令 ==="
printf "help\n" | "$O" -no_init -exit 2>&1 | grep -iE "gds|def|stream" | head -20
echo "=== 镜像内 layer.map / klayout 相关文件 ==="
find /OpenROAD-flow-scripts -maxdepth 4 -type f \( -name "*.map" -o -name "layer*" \) 2>/dev/null | head -20
echo "=== nangate45 vs sky130hd 平台目录对照 ==="
ls -1 /OpenROAD-flow-scripts/flow/platforms/nangate45 2>&1 | head -20
echo "--- sky130hd gds 目录大小 ---"
ls -l /OpenROAD-flow-scripts/flow/platforms/sky130hd/gds 2>&1
echo "=== apt 是否有 klayout（不安装） ==="
apt-cache policy klayout 2>&1 | head -8
echo "=== os-release ==="
grep -E "^(PRETTY|VERSION_ID)" /etc/os-release 2>&1
' 2>&1
echo
echo "=== ORFS sky130hd config.mk 中与 PDK 配置有关的键 ==="
docker run --rm --network=none --entrypoint sh openroad/orfs:latest -c '
grep -nE "PLACE_SITE|CORE_BELT|CLOCK_BUFFER|DONT_USE|power|ground|METAL[0-9]|layer|lef|lib|gds" \
  /OpenROAD-flow-scripts/flow/platforms/sky130hd/config.mk 2>/dev/null | head -40
' 2>&1
