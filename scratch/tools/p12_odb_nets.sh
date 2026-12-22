#!/bin/bash
# 取证：在失败运行留下的真实 cts.odb 上，检查非 SIGNAL 类型的 net 到底有哪些。
set -uo pipefail
WS=${1:-/home/aw/cda-orfs-work/run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b}
cat > "$WS/inspect.tcl" <<'TCL'
read_db cts.odb
set db [ord::get_db]
set block [[$db getChip] getBlock]
set iter [$block getNets]
set shown 0
while {[$iter hasNext]} {
  set net [$iter next]
  set st [$net getSignalType]
  if {$st ne "SIGNAL"} {
    puts "NET [$net getName] type=$st special=[$net isSpecial] wires=[[$net getSWires] size]"
    incr shown
  }
}
puts "non-signal nets: $shown"
set iter2 [$block getNets]
set total 0
while {[$iter2 hasNext]} { [$iter2 next]; incr total }
puts "total nets: $total"
TCL
docker run --rm -v "$WS":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'openroad -no_init -exit -threads 1 inspect.tcl 2>&1 | tail -25'
echo "rc=$?"
