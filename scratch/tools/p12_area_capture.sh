#!/bin/bash
# 取证：26Q4 里把 report_design_area 输出落进独立报告文件的真实可用机制。
set -uo pipefail
WS=${1:-/home/aw/cda-orfs-work/run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b}
cat > "$WS/area.tcl" <<'TCL'
read_db probe_route.odb
puts "CMDS_log: [info commands *log_stream*] | [info commands utl::*]"
catch {report_design_area} rv
puts "RETURN: '$rv'"
catch {utl::push_log_stream report_area.rpt} e1
puts "PUSH: $e1"
report_design_area
catch {utl::pop_log_stream} e2
puts "POP: $e2"
TCL
docker run --rm -v "$WS":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'openroad -no_init -exit -threads 1 area.tcl 2>&1 | tail -15; echo "--- file ---"; cat report_area.rpt 2>/dev/null'
echo "rc=$?"
