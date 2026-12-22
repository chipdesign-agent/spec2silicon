#!/bin/bash
# 取证：netlist.v 中常量/悬空引脚的真实写法（解释 OpenROAD 的 one_ 网从哪来）。
F=${1:-/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts/run-20261213T125217Z-42518f816f1049b28accf2119a75d194/netlist_v/v0001/netlist.v}
echo "file=$F"
echo "--- 1'b 计数 ---"
grep -c "1'b" "$F" || true
echo "--- 1'b 样例 ---"
grep -n "1'b" "$F" | head -5 || true
echo "--- 空连接 () 计数 ---"
grep -c '()' "$F" || true
echo "--- 空连接样例 ---"
grep -n '()' "$F" | head -5 || true
echo "--- assign 语句 ---"
grep -n "assign" "$F" | head -5 || true
