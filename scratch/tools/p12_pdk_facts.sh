#!/bin/bash
# 补齐 PDK 事实：SITE 名、Liberty cell 名、电源 pin 名（原样 grep）。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/pdk/ihp-sg13g2
echo "=== CoreSite 出现位置 ==="
grep -rn "CoreSite" lef/ | head -5
echo "=== SITE 声明 ==="
grep -n "SITE" lef/sg13g2_tech.lef | head -10
grep -n "SITE" lef/sg13g2_stdcell.lef | head -10
echo "=== Liberty cell 声明样本 ==="
grep -nE "^cell" lib/sg13g2_stdcell_typ_1p20V_25C.lib | head -8
grep -c "^cell" lib/sg13g2_stdcell_typ_1p20V_25C.lib
echo "=== Liberty 里的 VDD/VSS pin ==="
grep -nE "VDD|VSS" lib/sg13g2_stdcell_typ_1p20V_25C.lib | head -8
echo "=== Liberty 单位 ==="
grep -nE "bus_bit_name_style|units|nom_corner|time_unit|capacitive_unit|pulling" lib/sg13g2_stdcell_typ_1p20V_25C.lib | head -12
echo "=== 建镜像进度 ==="
tail -6 /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/out/p12_demo_build.log
