#!/bin/bash
# 从暂存的 tech lef 原样提取层名与 RC 相关层，避免凭记忆填 PDK 配置。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/pdk/ihp-sg13g2
echo "=== tech lef 中的 LAYER 名（ Routing 层） ==="
grep -E "^[[:space:]]*LAYER" lef/sg13g2_tech.lef | awk '{print $2}' | sort -u
echo "=== stdcell lef 中的 LAYER 名 ==="
grep -E "^[[:space:]]*LAYER" lef/sg13g2_stdcell.lef | awk '{print $2}' | sort -u | head -30
echo "=== SITE 名 ==="
grep -E "^[[:space:]]*SITE" lef/sg13g2_tech.lef | awk '{print $2}' | sort -u | head -20
echo "=== map 文件里的 EDI 层名（前 30 个唯一） ==="
awk '!/^#/ && NF {print $1}' sg13g2.map | sort -u | head -30
echo "=== lib 顶层 cell 名前缀样本 ==="
grep -oE '^cell *\(sg13g2_[a-z0-9_]+\)' lib/sg13g2_stdcell_typ_1p20V_25C.lib | sed 's/cell *(//;s/)//' | head -12
echo "=== lib 中 pin 电源名 ==="
grep -oE '^ *pin *\(V[DS]S?[A-Z]*\)' lib/sg13g2_stdcell_typ_1p20V_25C.lib | sort -u | head
