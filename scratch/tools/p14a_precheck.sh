#!/usr/bin/env bash
# 删除前最后一次核对：chrome-* 里除了浏览器 profile 还有没有别的证据文件。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
ls -d scratch/chrome-* 2>/dev/null
echo "=== 非 Default/ 子路径的顶层内容（取样前 3 个） ==="
for d in $(ls -d scratch/chrome-* 2>/dev/null | head -3); do
  echo "--- $d"
  ls "$d" | head -8
done
echo "=== 抽样找 png/json/xml（排除 profile 内部） ==="
find scratch/chrome-* -maxdepth 2 \( -name '*.png' -o -name '*.json' -o -name '*.xml' \) 2>/dev/null | head -10
echo "=== C 盘空闲 ==="
df -h /mnt/c | tail -1
