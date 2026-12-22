#!/bin/bash
# 取证：ORFS 配方里如何处理 one_/zero_ 常量网与 setSpecial（官方做法优先）。
set -uo pipefail
docker run --rm --entrypoint sh cda-eda:phase12-demo -c '
  echo "=== grep setSpecial / one_ / zero_ in ORFS ==="
  grep -rn "setSpecial\|one_\|zero_" /OpenROAD-flow-scripts/flow 2>/dev/null | head -20
  echo "=== grep global_connect 用法 ==="
  grep -rn "global_connect\|add_global_connection" /OpenROAD-flow-scripts/flow/scripts /OpenROAD-flow-scripts/flow/*.mk 2>/dev/null | head -20
' 2>&1 | tail -40

NET=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts/run-20261213T125217Z-42518f816f1049b28accf2119a75d194/netlist_v/v0001/netlist.v
echo "=== netlist 里的 1'b1 出现次数 ==="
grep -c "1'b1" "$NET"
grep -n "1'b1" "$NET" | head -5
