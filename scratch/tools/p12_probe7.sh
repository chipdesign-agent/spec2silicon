#!/bin/bash
# Phase 12 探测第 7 步：OpenROAD 是否能原生写 GDS + ORFS 6_final 的 GDS 步骤来源 + sky130hd 全文件树。
set -u
docker run --rm --network=none --entrypoint sh openroad/orfs:latest -c '
O=/OpenROAD-flow-scripts/tools/install/OpenROAD/bin/openroad
echo "=== openroad -help 全文里 gds 相关 ==="
"$O" -help 2>&1 | grep -iE "gds" | head -10
echo "=== 直接试 write_gds（空 odb）看命令是否存在 ==="
cat > /tmp/t.tcl <<"TCL"
puts "START"
if {[llength [info commands *gds*]] == 0} { puts "NO_GDS_COMMANDS" } else { puts "GDS_CMDS: [info commands *gds*]" }
if {[llength [info commands *def*]] == 0} { puts "NO_DEF_COMMANDS" } else { puts "DEF_CMDS: [info commands *def*]" }
TCL
"$O" -exit /tmp/t.tcl 2>&1 | tail -8
echo "=== ORFS 6_final 里 GDS 步骤 ==="
grep -rnE "gds|klayout|stream_out" /OpenROAD-flow-scripts/flow/scripts/6_final.tcl 2>/dev/null | head -15
echo "=== ORFS 平台 makefile 中 gds 相关 ==="
grep -rn "klayout" /OpenROAD-flow-scripts/flow/scripts/*.mk /OpenROAD-flow-scripts/flow/Makefile 2>/dev/null | head -10
echo "=== sky130hd 平台全部文件（含 layer map 候选） ==="
find /OpenROAD-flow-scripts/flow/platforms/sky130hd -maxdepth 2 -type f | sed "s|.*/sky130hd/||" | sort | head -60
' 2>&1
