#!/bin/bash
# 取证 v3：用 26Q4 真实存在的方法（getSigType/isSpecial/getITerms）定位 one_ 的来源。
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
  set st [$net getSigType]
  if {$st ne "SIGNAL"} { lappend odd "[$net getName]:$st/special=[$net isSpecial]" }
}
puts "non-signal: $odd"
foreach net $nets {
  if {[$net getName] in {one_ zero_}} {
    puts "=== [$net getName] sigType=[$net getSigType] special=[$net isSpecial] wireType=[$net getWireType]"
    puts "  BTerms: [join [lmap bt [$net getBTerms] {format "%s(%s)" [$bt getName] [$bt getDirection]}] ", "]"
    set insts {}
    foreach it [$net getITerms] {
      lappend insts "[$it getInst getName].[$it getPin getName]"
    }
    puts "  ITerms n=[llength $insts]: [join [lrange $insts 0 8] ", "]"
  }
}
TCL
docker run --rm -v "$WS":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'openroad -no_init -exit -threads 1 inspect.tcl 2>&1 | tail -20'
echo "rc=$?"
