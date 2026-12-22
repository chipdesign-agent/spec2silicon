#!/bin/bash
# 取证：scratch/pdk/ihp-sg13g2 与镜像内平台文件是否逐字节一致（决定 COMPAT.md 的 PDK 来源措辞）。
set -uo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
cd "$REPO" || exit 1

echo "########## 镜像内 ihp-sg13g2 平台目录 ##########"
docker run --rm --network=none --entrypoint sh cda-eda:phase12-demo -c '
B=/OpenROAD-flow-scripts/flow/platforms/ihp-sg13g2
ls -d $B 2>/dev/null || { echo "NOT_FOUND $B"; exit 0; }
find $B -maxdepth 3 -type f \( -name "*.lib" -o -name "*.lef" -o -name "*.gds" -o -name "*.map" \) | sort | while read -r f; do
  printf "%s  %s\n" "$(sha256sum "$f" | cut -c1-64)" "${f#$B/}"
done
' > /tmp/p12_image_pdk.txt
cat /tmp/p12_image_pdk.txt

echo "########## 仓库 scratch 副本 ##########"
find scratch/pdk/ihp-sg13g2 -type f | sort | while read -r f; do
  printf "%s  %s\n" "$(sha256sum "$f" | cut -c1-64)" "${f#scratch/pdk/ihp-sg13g2/}"
done

echo "########## 逐个比对（按相对路径） ##########"
for rel in lib/sg13g2_stdcell_typ_1p20V_25C.lib lef/sg13g2_tech.lef lef/sg13g2_stdcell.lef \
           gds/sg13g2_stdcell.gds; do
  a=$(sha256sum "scratch/pdk/ihp-sg13g2/$rel" 2>/dev/null | cut -c1-64)
  b=$(grep -F "  $rel" /tmp/p12_image_pdk.txt | cut -c1-64)
  if [ -n "$a" ] && [ "$a" = "$b" ]; then echo "IDENTICAL  $rel"; else
    echo "DIFFERENT  $rel  repo=${a:0:16} image=${b:0:16}"
  fi
done
echo "layers.map 在镜像里的对应物："
grep -i "map" /tmp/p12_image_pdk.txt | head
