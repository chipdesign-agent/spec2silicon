#!/bin/bash
# 取证：定位 one_ 到底在哪一步出现（link_design / global_connect / CTS），并读 ORFS floorplan.tcl 顶部注释。
set -uo pipefail
WS=${1:-/home/aw/cda-orfs-work/run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b}
cat > "$WS/trace.tcl" <<'TCL'
proc non_signal {tag} {
  set db [ord::get_db]
  set block [[$db getChip] getBlock]
  set out {}
  foreach net [$block getNets] {
    if {[$net getSigType] ne "SIGNAL"} { lappend out "[$net getName]:[$net getSigType]/sp=[$net isSpecial]" }
  }
  puts "STEP $tag -> $out"
}
source config.tcl
foreach lef $LEFS { read_lef $lef }
read_liberty cells.lib
read_verilog netlist.v
link_design $TOP
non_signal link_design
set_units -time ns
create_clock -name core_clock -period $CLOCK_PERIOD [get_ports $CLOCK_PORT]
initialize_floorplan -utilization $UTILIZATION -aspect_ratio 1 -core_space $CORE_SPACE -site $SITE
make_tracks
add_global_connection -net $POWER_NET -inst_pattern .* -pin_pattern $POWER_PIN -power
add_global_connection -net $GROUND_NET -inst_pattern .* -pin_pattern $GROUND_PIN -ground
non_signal pre_global_connect
global_connect
non_signal post_global_connect
TCL
docker run --rm -v "$WS":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'openroad -no_init -exit -threads 1 trace.tcl 2>&1 | grep -E "^STEP|ERROR|Warning" | head -20'
echo "--- ORFS floorplan.tcl 顶部 ---"
docker run --rm --entrypoint sh cda-eda:phase12-demo -c 'sed -n "1,30p" /OpenROAD-flow-scripts/flow/scripts/floorplan.tcl' 2>&1 | head -32
