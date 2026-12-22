#!/bin/bash
# 取证：DRT-0305 官方说明 + ORFS 对 power/special net 的真实处理配方。
set -uo pipefail
docker run --rm --entrypoint sh cda-eda:phase12-demo -c '
  echo "=== DRT-0305 man（纯文本） ==="
  cat /OpenROAD-flow-scripts/tools/install/OpenROAD/share/openroad/man/cat/cat3/DRT-0305.3
  echo
  echo "=== deletePowerNets.tcl ==="
  cat /OpenROAD-flow-scripts/flow/scripts/deletePowerNets.tcl
  echo "=== ORFS 里 add_global_connection 的用法 ==="
  grep -rn "add_global_connection" /OpenROAD-flow-scripts/flow/scripts/*.tcl | head -20
' 2>&1 | tail -80
