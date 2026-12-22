#!/bin/bash
# 取证 v2：26Q4 里 getNets 返回的是对象列表（不是迭代器），foreach 遍历非 SIGNAL 网络。
set -uo pipefail
WS=${1:-/home/aw/cda-orfs-work/run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b}
cat > "$WS/inspect.tcl" <<'TCL'
read_db cts.odb
set db [ord::get_db]
set block [[$db getChip] getBlock]
set nets [$block getNets]
puts "total nets: [llength $nets]"
set odd {}
foreach net $nets {
  set st [$net getSignalType]
  if {$st ne "SIGNAL"} { lappend odd "[$net getName]:$st/special=[$net isSpecial]" }
}
puts "non-signal: $odd"
foreach net $nets {
  if {[$net getName] eq "one_"} {
    puts "one_ pins:"
    foreach pt [$net getPTerms] { puts "  [$pt getName] <- [$pt getInst getName] type=[$pt getDirection]" }
    puts "  drivers=[$net getIterms]  routable=[$net getRouteable]  type=[$net getSignalType]"
  }
}
TCL
docker run --rm -v "$WS":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'openroad -no_init -exit -threads 1 inspect.tcl 2>&1 | tail -25'
echo "rc=$?"
