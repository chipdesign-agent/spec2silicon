#!/bin/bash
# 取证：netlist.v 里 one_/zero_ 常量网的真实来源与连接方式。
RUN=${1:-run-20261213T125217Z-42518f816f1049b28accf2119a75d194}
F=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts/$RUN/netlist_v/v0001/netlist.v
[ -f "$F" ] || F=$(ls /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts/$RUN/netlist_v/v0001/*)
echo "file=$F"
echo "=== one_ 出现的行（前 12 条） ==="
grep -n "one_" "$F" | head -12
echo "=== zero_ 出现的行（前 6 条） ==="
grep -n "zero_" "$F" | head -6
echo "=== module 头部声明 ==="
sed -n '1,40p' "$F"
echo "=== VDD/VSS 是否已在网表里连接 ==="
grep -c "VDD" "$F"; grep -c "VSS" "$F"
