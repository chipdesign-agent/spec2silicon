#!/bin/bash
# 取证：在失败工作区里跑完整后端（含 one_ 常量网按 TritonRoute 提示登记为 special net）。
set -uo pipefail
WS=${1:-/home/aw/cda-orfs-work/run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b}
NET=$(grep -c "(\s*)" "$WS/netlist.v" 2>/dev/null || echo "?")
echo "悬空引脚写法出现次数: $NET"
grep -n "()" "$WS/netlist.v" | head -3
cat > "$WS/flow_probe.tcl" <<'TCL'
source config.tcl
set progress [open probe_flow.rpt {WRONLY CREAT}]
puts $progress "SIGNOFF false"
puts $progress "PDK $PDK_ID"
flush $progress
proc checkpoint {name} {
  global progress
  write_db probe_${name}.odb
  puts $progress "STEP $name COMPLETE"
  flush $progress
}
foreach lef $LEFS { read_lef $lef }
read_liberty cells.lib
read_verilog netlist.v
link_design $TOP
set_units -time ns
puts $progress "TIME_UNIT ns"
create_clock -name core_clock -period $CLOCK_PERIOD [get_ports $CLOCK_PORT]
set data_inputs [all_inputs -no_clocks]
set_input_delay [expr {$CLOCK_PERIOD * 0.2}] -clock core_clock $data_inputs
set_output_delay [expr {$CLOCK_PERIOD * 0.2}] -clock core_clock [all_outputs]
initialize_floorplan -utilization $UTILIZATION -aspect_ratio 1 -core_space $CORE_SPACE -site $SITE
make_tracks
add_global_connection -net $POWER_NET -inst_pattern .* -pin_pattern $POWER_PIN -power
add_global_connection -net $GROUND_NET -inst_pattern .* -pin_pattern $GROUND_PIN -ground
# TritonRoute 提示：非常量布线需求的 POWER/GROUND 型常量网必须先登记为 special net
set block [ord::get_db_block]
foreach net [$block getNets] {
  if {[$net getSigType] in {POWER GROUND} && ![$net isSpecial]} {
    $net setSpecial
    puts "SPECIAL [$net getName]"
  }
}
global_connect
checkpoint floorplan
place_pins -hor_layers $PIN_H_LAYER -ver_layers $PIN_V_LAYER
global_placement -density $DENSITY
detailed_placement
check_placement -verbose
checkpoint place
clock_tree_synthesis -root_buf $CLOCK_BUFFER -buf_list $CLOCK_BUFFERS
repair_clock_nets
detailed_placement
check_placement -verbose
set_propagated_clock [all_clocks]
checkpoint cts
set_routing_layers -signal $SIGNAL_LAYERS -clock $CLOCK_LAYERS
global_route -guide_file probe_route.guide
detailed_route -output_drc probe_drc.rpt
checkpoint route
write_def probe_design.def
puts $progress "STEP def COMPLETE"
estimate_parasitics -global_routing
report_checks -path_delay max -format full_clock_expanded -digits 6 > probe_checks.rpt
report_worst_slack -max -digits 6 > probe_wns.rpt
report_design_area > probe_area.rpt
puts $progress "STEP reports COMPLETE"
close $progress
TCL
echo "start=$(date -u +%H:%M:%S)"
docker run --rm -v "$WS":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'openroad -no_init -exit -threads 1 flow_probe.tcl > probe_full.log 2>&1; echo rc=$?' 
echo "end=$(date -u +%H:%M:%S)"
tail -n 25 "$WS/probe_full.log"
