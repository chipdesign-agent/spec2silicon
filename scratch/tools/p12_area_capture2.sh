#!/bin/bash
# 取证：26Q4 下 report_design_area 落盘到独立文件的每一种候选机制（只信真实输出）。
set -uo pipefail
WS=${1:-/home/aw/cda-orfs-work/run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b}
cat > "$WS/area2.tcl" <<'TCL'
read_db probe_route.odb
puts "=== A: 重定向 > ==="
catch {report_design_area > a.rpt} ea
puts "A err: '$ea'"
puts "A exists: [file exists a.rpt]"

puts "=== B: utl::redirectFileBegin/End ==="
catch {utl::redirectFileBegin b.rpt} eb1
catch {report_design_area} eb2
catch {utl::redirectFileEnd} eb3
puts "B begin='$eb1' run='$eb2' end='$eb3'"

puts "=== C: utl::teeFileBegin/End ==="
catch {utl::teeFileBegin c.rpt} ec1
catch {report_design_area} ec2
catch {utl::teeFileEnd} ec3
puts "C begin='$ec1' run='$ec2' end='$ec3'"

puts "=== D: tee ==="
catch {tee d.rpt {report_design_area}} ed
puts "D err: '$ed'"

puts "=== E: 其它面积相关命令 ==="
puts "CMDS: [info commands *area*]"
TCL
docker run --rm -v "$WS":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'rm -f a.rpt b.rpt c.rpt d.rpt; openroad -no_init -exit -threads 1 area2.tcl 2>&1 | tail -30; echo "=== files ==="; for f in a.rpt b.rpt c.rpt d.rpt; do echo "-- $f --"; cat $f 2>/dev/null || echo "(不存在)"; done'
echo "rc=$?"
