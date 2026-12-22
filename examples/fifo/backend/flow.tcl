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
# OpenROAD 26Q4 实测没有 remove_from_collection（help 报 STA-0160）；时钟端口由
# all_inputs 的 -no_clocks 选项排除，前提是本行之前已经 create_clock。
set data_inputs [all_inputs -no_clocks]
set_input_delay [expr {$CLOCK_PERIOD * 0.2}] -clock core_clock $data_inputs
set_output_delay [expr {$CLOCK_PERIOD * 0.2}] -clock core_clock [all_outputs]
initialize_floorplan -utilization $UTILIZATION -aspect_ratio 1 -core_space $CORE_SPACE -site $SITE
make_tracks
add_global_connection -net $POWER_NET -inst_pattern .* -pin_pattern $POWER_PIN -power
add_global_connection -net $GROUND_NET -inst_pattern .* -pin_pattern $GROUND_PIN -ground
# TritonRoute 26Q4 实测：link_design 之后 odb 里会出现一条 sigType=POWER、isSpecial=0
# 的常量网 one_（该名字在 Yosys 网表里 0 次出现，也无 1'b / 悬空 ()，即由工具自建），
# detailed_route 因此报 [ERROR DRT-0305] 并中止。错误原文要求 "Move to special nets."，
# 这里严格按工具自身的指示把它登记为 special net，不改动 PDK、不放宽 DRC。
foreach net [[ord::get_db_block] getNets] {
    if {[$net getSigType] in {POWER GROUND} && ![$net isSpecial]} {
        $net setSpecial
        puts $progress "SPECIAL_NET [$net getName]"
    }
}
flush $progress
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
# 26Q4 实测 report_design_area 走 C++ utl::report，Tcl 的 `>` 重定向对它无效
# （文件不生成，文本只进 stdout/-log）。utl::redirectFileBegin/End 是真实可用的替代，
# 与 ORFS flow-util.tcl 的 redirect_begin 同源。
utl::redirectFileBegin report_area.rpt
report_design_area
utl::redirectFileEnd
puts $progress "STEP reports COMPLETE"
flush $progress
close $progress
