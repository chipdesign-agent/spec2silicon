# 演示级后端；所有配置来自受校验并暂存的 config.tcl，不改写 PDK。
source config.tcl
set progress [open report_flow.rpt {WRONLY CREAT EXCL}]
puts $progress "SIGNOFF false"
puts $progress "PDK $PDK_ID"
puts $progress "TOP $TOP"
flush $progress
proc checkpoint {name} {
    global progress
    write_db ${name}.odb
    puts $progress "STEP $name COMPLETE"
    flush $progress
}
foreach lef $LEFS { read_lef $lef }
read_liberty cells.lib
read_verilog netlist.v
link_design $TOP
set_units -time ns
puts $progress "TIME_UNIT ns"
flush $progress
create_clock -name core_clock -period $CLOCK_PERIOD [get_ports $CLOCK_PORT]
set io_ports [get_ports *]
set data_inputs [remove_from_collection [all_inputs] [get_ports $CLOCK_PORT]]
set_input_delay [expr {$CLOCK_PERIOD * 0.2}] -clock core_clock $data_inputs
set_output_delay [expr {$CLOCK_PERIOD * 0.2}] -clock core_clock [all_outputs]
initialize_floorplan -utilization $UTILIZATION -aspect_ratio 1 -core_space $CORE_SPACE -site $SITE
make_tracks
add_global_connection -net $POWER_NET -inst_pattern .* -pin_pattern $POWER_PIN -power
add_global_connection -net $GROUND_NET -inst_pattern .* -pin_pattern $GROUND_PIN -ground
global_connect
set_wire_rc -signal -layer $SIGNAL_RC_LAYER
set_wire_rc -clock -layer $CLOCK_RC_LAYER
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
global_route -guide_file route.guide
detailed_route -output_drc report_drc.rpt
checkpoint route
write_def design.def
puts $progress "STEP def COMPLETE"
flush $progress
estimate_parasitics -global_routing
report_checks -path_delay max -format full_clock_expanded -digits 6 > report_checks.rpt
report_worst_slack -max -digits 6 > report_wns.rpt
report_design_area > report_area.rpt
puts $progress "STEP reports COMPLETE"
flush $progress
close $progress
