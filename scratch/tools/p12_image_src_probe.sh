#!/bin/bash
# 取证：镜像内是否有 OpenROAD 源码/ORFS 配方，可用来解释 DRT-0305 的判定条件。
set -uo pipefail
docker run --rm --entrypoint sh cda-eda:phase12-demo -c '
  echo "=== 可能的源码目录 ==="
  ls -d /OpenROAD* /app /opt/openroad* /usr/local/src 2>/dev/null
  echo "=== which openroad ==="
  command -v openroad; ls -la $(dirname $(readlink -f $(command -v openroad))) 2>/dev/null | head -20
  echo "=== 搜 DRT-0305 文本（二进制里也搜） ==="
  for f in $(command -v openroad); do strings -n 20 "$f" 2>/dev/null | grep -n "not routable by TritonRoute" | head -3; done
  echo "=== orfs flow 脚本 ==="
  ls /app/flow 2>/dev/null | head
' 2>&1 | tail -40
