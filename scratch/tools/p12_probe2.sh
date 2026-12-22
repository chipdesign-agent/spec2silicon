#!/bin/bash
# Phase 12 环境探测第 2 步：定位镜像内工具真实路径与 PDK 布局（只读）。
set -u
docker run --rm --network=none --entrypoint sh openroad/orfs:latest -c '
echo "=== tools/install ==="
ls -1 /OpenROAD-flow-scripts/tools/install 2>&1
echo
echo "=== 真实可执行文件 ==="
for p in \
  /OpenROAD-flow-scripts/tools/install/OpenROAD/bin/openroad \
  /OpenROAD-flow-scripts/tools/install/yosys/bin/yosys \
  /OpenROAD-flow-scripts/tools/install/klayout/bin/klayout \
  /OpenROAD-flow-scripts/tools/install/symbiyosys/bin/sby \
  /usr/bin/klayout /usr/local/bin/klayout \
  /OpenROAD-flow-scripts/tools/install/magic/bin/magic \
  /OpenROAD-flow-scripts/tools/install/netgen/bin/netgen ; do
  if [ -x "$p" ]; then echo "OK   $p"; else echo "MISS $p"; fi
done
echo
echo "=== 全盘搜 openroad/klayout/magic/netgen 可执行 ==="
find / -xdev -type f \( -name openroad -o -name klayout -o -name magic -o -name netgen -o -name yosys \) 2>/dev/null | head -30
echo
echo "=== PDK_ROOT / SCL ==="
echo "PDK_ROOT=[$PDK_ROOT]"
env | grep -iE "^PDK|^SCL|^OPENROAD|^YOSYS|^ORFS" | sort
echo
echo "=== PDK 目录 ==="
ls -1 /OpenROAD-flow-scripts/PDK 2>&1 | head
ls -1 /openlane/PDK 2>&1 | head
find / -xdev -maxdepth 4 -type d -name "sky130*" 2>/dev/null | head -20
echo
echo "=== df -h（容器） ==="
df -h / /OpenROAD-flow-scripts 2>&1
' 2>&1
