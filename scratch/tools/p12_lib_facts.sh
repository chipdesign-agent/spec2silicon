#!/bin/bash
# Liberty 结构核对：文件头、cell 声明、pin 名、电源 pin（原样输出）。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/pdk/ihp-sg13g2/lib
F=sg13g2_stdcell_typ_1p20V_25C.lib
echo "=== 文件头 25 行 ==="
sed -n '1,25p' "$F"
echo "=== cell 声明（去前导空格） ==="
grep -nE "^[[:space:]]*cell[[:space:]]*\(" "$F" | head -8
grep -cE "^[[:space:]]*cell[[:space:]]*\(" "$F"
echo "=== 电源/地相关 ==="
grep -niE "vdd|vss" "$F" | head -10
echo "=== 一个 dfrbp cell 的 pin 列表 ==="
awk '/cell *\(sg13g2_dfrbp_1\)/,/^\}/' "$F" | grep -nE "pin *\(l" | head -15
echo "=== 文件编码 ==="
file "$F"
