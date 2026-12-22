#!/bin/bash
# Phase 12 环境探测第 3 步：三个候选镜像的 PATH 可用性 + sky130hd 平台文件布局（只读）。
set -u
probe_image() {
  local img="$1"
  echo "############ $img ############"
  docker run --rm --network=none --entrypoint sh "$img" -c '
echo "PATH=$PATH"
for t in yosys openroad klayout magic netgen; do
  printf "%-8s %s\n" "$t" "$(command -v "$t" 2>/dev/null || echo NOT_IN_PATH)"
done
echo "--- versions (若 in PATH) ---"
command -v yosys   >/dev/null 2>&1 && yosys -V 2>&1 | head -2
command -v openroad >/dev/null 2>&1 && openroad -version 2>&1 | head -2
echo "--- PDK_ROOT=[$PDK_ROOT] ---"
env | grep -iE "^(PDK|SCL|OPENROAD|YOSYS|ORFS)" | sort
' 2>&1
  echo
}
probe_image cda-eda:phase12-orfs
probe_image cda-eda:phase12

echo "############ sky130hd 平台文件（在 phase12-orfs 内） ############"
docker run --rm --network=none --entrypoint sh cda-eda:phase12-orfs -c '
P=/OpenROAD-flow-scripts/flow/platforms/sky130hd
echo "=== $P 顶层 ==="
ls -1 "$P" 2>&1
for d in lef lib gds tech_ref via def; do
  echo "=== $d ==="
  ls -1 "$P/$d" 2>&1 | head -12
done
echo "=== *.conf/*.map 文件 ==="
find "$P" -maxdepth 2 -type f \( -name "*.map" -o -name "*.conf" -o -name "*layer*" \) 2>/dev/null | head -20
echo "=== 平台目录总大小 / .lib .lef 明细 ==="
du -sh "$P" 2>/dev/null
find "$P" -maxdepth 2 -type f \( -name "*.lib" -o -name "*.lef" \) -exec ls -l {} \; 2>/dev/null | awk "{print \$5, \$9}" | sort -k2 | head -25
' 2>&1
