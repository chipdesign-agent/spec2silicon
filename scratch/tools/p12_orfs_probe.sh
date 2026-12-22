#!/bin/bash
# 取证：镜像内 /OpenROAD-flow-scripts 的结构与路由阶段对 special net 的处理。
set -uo pipefail
docker run --rm --entrypoint sh cda-eda:phase12-demo -c '
  ls /OpenROAD-flow-scripts | head -30
  echo "=== flow 目录 ==="
  ls /OpenROAD-flow-scripts/flow/scripts 2>/dev/null | head -30
  echo "=== 源码是否存在 ==="
  ls -d /OpenROAD-flow-scripts/OpenROAD 2>/dev/null || echo "无 OpenROAD 源码目录"
  echo "=== grep DRT-0305 源 ==="
  grep -rn "not routable by TritonRoute" /OpenROAD-flow-scripts 2>/dev/null | head -5
  echo "=== grep special net 处理 ==="
  grep -rln "add_global_connection\|special" /OpenROAD-flow-scripts/flow/scripts 2>/dev/null | head
' 2>&1 | tail -40
