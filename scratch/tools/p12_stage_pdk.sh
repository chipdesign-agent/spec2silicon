#!/bin/bash
# Phase 12：把镜像内的 ihp-sg13g2 平台文件逐字节复制到仓库可见目录（不改写内容）。
set -eu
DEST=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/pdk/ihp-sg13g2
mkdir -p "$DEST/lef" "$DEST/lib" "$DEST/gds"
docker run --rm --network=none -v "$DEST":/pdk --entrypoint sh openroad/orfs:latest -c '
P=/OpenROAD-flow-scripts/flow/platforms/ihp-sg13g2
cp "$P/lef/sg13g2_tech.lef"        /pdk/lef/
cp "$P/lef/sg13g2_stdcell.lef"     /pdk/lef/
cp "$P/lib/sg13g2_stdcell_typ_1p20V_25C.lib" /pdk/lib/
cp "$P/gds/sg13g2_stdcell.gds"     /pdk/gds/
cp "$P/sg13g2.map"                 /pdk/
echo "=== 复制后与原文件 sha256 对照 ==="
for pair in "lef/sg13g2_tech.lef lef/sg13g2_tech.lef" \
            "lef/sg13g2_stdcell.lef lef/sg13g2_stdcell.lef" \
            "lib/sg13g2_stdcell_typ_1p20V_25C.lib lib/sg13g2_stdcell_typ_1p20V_25C.lib" \
            "gds/sg13g2_stdcell.gds gds/sg13g2_stdcell.gds" \
            "sg13g2.map sg13g2.map"; do
  set -- $pair
  a=$(sha256sum "$P/$1" | cut -c1-16)
  b=$(sha256sum "/pdk/$2" | cut -c1-16)
  [ "$a" = "$b" ] && echo "SAME $a  $1" || echo "DIFF $a vs $b  $1"
done
'
echo "=== 宿主侧视角 ==="
find "$DEST" -type f -printf "%s\t%p\n" | sort -k2
