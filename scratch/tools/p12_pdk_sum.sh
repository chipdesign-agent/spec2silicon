#!/bin/bash
# 宿主侧独立重算暂存 PDK 的 sha256，与容器内报告的前 16 位比对。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/pdk/ihp-sg13g2
sha256sum lef/sg13g2_tech.lef lef/sg13g2_stdcell.lef \
          lib/sg13g2_stdcell_typ_1p20V_25C.lib gds/sg13g2_stdcell.gds sg13g2.map \
  | awk '{print substr($1,1,16), $2}'
echo "--- 期望（容器内）---"
echo "054f5b7b24d72365 lef/sg13g2_tech.lef"
echo "c9bbc02d0c2cba3b lef/sg13g2_stdcell.lef"
echo "7677a8918689f452 lib/sg13g2_stdcell_typ_1p20V_25C.lib"
echo "ab9f2802c78935d4 gds/sg13g2_stdcell.gds"
echo "7a359ddacd8f4517 sg13g2.map"
