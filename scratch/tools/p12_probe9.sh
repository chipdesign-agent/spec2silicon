#!/bin/bash
# Phase 12 探测第 9 步：sg130g2 平台完整配置（层名/电源网/时钟 buffer/map 路径），全部原样输出。
set -u
docker run --rm --network=none --entrypoint sh openroad/orfs:latest -c '
P=/OpenROAD-flow-scripts/flow/platforms/ihp-sg13g2
echo "=== *.map 定位 ==="
find /OpenROAD-flow-scripts -type f -name "*.map" 2>/dev/null
echo "=== sg13g2.map 原文 ==="
cat "$P/sg130g2.map" 2>&1 | head -40
echo "=== config.mk 全文（去掉注释行） ==="
grep -vE "^\s*#" "$P/config.mk" 2>&1 | grep -vE "^\s*$" | head -70
echo "=== lef/lib/gds 关键文件大小 ==="
ls -l "$P/lef/sg13g2_tech.lef" "$P/lef/sg13g2_stdcell.lef" "$P/lib/sg13g2_stdcell_typ_1p20V_25C.lib" "$P/gds/sg13g2_stdcell.gds" 2>&1
' 2>&1
