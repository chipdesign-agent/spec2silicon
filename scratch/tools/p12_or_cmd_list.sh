#!/bin/bash
# 取证：flow.tcl 里用到的每个 OpenROAD 26Q4 命令是否真实存在（-no_init 形态）。
set -uo pipefail
WORK=$(mktemp -d /tmp/p12-or-cmds.XXXXXX)
cd "$WORK"
cat > probe.tcl <<'TCL'
set cmds {
  write_db read_lef read_liberty read_verilog link_design set_units create_clock
  get_ports all_inputs all_outputs set_input_delay set_output_delay remove_from_collection
  initialize_floorplan make_tracks add_global_connection global_connect set_wire_rc
  place_pins global_placement detailed_placement check_placement
  clock_tree_synthesis repair_clock_nets set_propagated_clock set_routing_layers
  global_route detailed_route write_def estimate_parasitics
  report_checks report_worst_slack report_design_area remove_from_collection
}
set ok {}
set missing {}
foreach c $cmds { if {[info command $c] eq $c} { lappend ok $c } else { lappend missing $c } }
puts "MISSING: $missing"
TCL
docker run --rm -v "$WORK":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'openroad -no_init -exit -threads 1 probe.tcl 2>&1 | tail -6'
echo "rc=$?"
