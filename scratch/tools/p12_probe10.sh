#!/bin/bash
# Phase 12 探测第 10 步：确认 map 文件名与内容、电源网名、CTS buffer 列表（原样输出）。
set -u
docker run --rm --network=none --entrypoint sh openroad/orfs:latest -c '
P=/OpenROAD-flow-scripts/flow/platforms/ihp-sg13g2
echo "=== 目录里所有 *map* 文件 ==="
ls -l "$P" | grep -i map
echo "=== sg13g2.map 原文（前 45 行） ==="
sed -n "1,45p" "$P/sg13g2.map" 2>&1
echo "=== global_connect.tcl ==="
cat "$P/global_connect.tcl" 2>&1
echo "=== pdn.tcl 中的 VDD/VSS 名 ==="
grep -nE "VDD|VSS|power|ground|name" "$P/pdn.tcl" 2>&1 | head -20
echo "=== CTS/时钟 buffer 相关 ==="
grep -rnE "CLK_BUFFER|CTS_BUF|clock_buffer|CLKBUF" "$P"/*.tcl "$P"/config.mk /OpenROAD-flow-scripts/flow/scripts/variables.mk 2>/dev/null | head -20
echo "=== 标准单元里的 buf/clkbuf 名（从 lef 取顶层 CELL 名样本） ==="
grep -oE "^MACRO sg13g2_[a-z0-9_]+" "$P/lef/sg13g2_stdcell.lef" 2>/dev/null | sed "s/MACRO //" | sort | head -40
' 2>&1
