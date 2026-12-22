#!/bin/bash
# 取 ORFS 对 sg13g2 的布线层/RC 层/时钟层默认值（原样），避免凭记忆填配置。
set -u
docker run --rm --network=none --entrypoint sh openroad/orfs:latest -c '
P=/OpenROAD-flow-scripts/flow
echo "=== 5_route.tcl 中 set_routing_layers ==="
grep -rn "set_routing_layers" "$P"/scripts/*.tcl "$P"/platforms/ihp-sg13g2/* 2>/dev/null | head
echo "=== variables.mk 中 GRT/CLOCK 层默认 ==="
grep -nE "ROUTING_LAYER|CLOCK_LAYER|GRT_|MIN_ROUTE|MAX_ROUTE" "$P"/scripts/variables.mk | head -20
echo "=== ihp-sg13g2 setRC / rc 层 ==="
ls "$P"/platforms/ihp-sg13g2/*.tcl
grep -rnE "set_wire_rc|signal -layer|clock -layer" "$P"/platforms/ihp-sg13g2/ "$P"/scripts/ 2>/dev/null | head -10
echo "=== place_pins 用层（IO_PLACER）==="
grep -rn "IO_PLACER" "$P"/scripts/2_floorplan.tcl "$P"/platforms/ihp-sg13g2/config.mk | head
echo "=== CTS 缓冲列表 ==="
grep -rnE "CTS_BUF_LIST|clkbuf_setup_s|CLK_BUFFER" "$P"/scripts/4_cts.tcl "$P"/scripts/variables.mk | head -10
' 2>&1
