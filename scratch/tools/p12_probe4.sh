#!/bin/bash
# Phase 12 取证第 4 步：核对已有 ORFS 真实产物（只读，不写不删）。
set -u
echo "=== 宿主 /home/aw/cda-orfs-work ==="
ls -1 /home/aw/cda-orfs-work 2>&1 | head -20
echo
echo "=== phase12-work volume 顶层 ==="
docker run --rm --network=none -v phase12-work:/pw:ro --entrypoint sh openroad/orfs:latest -c '
du -sh /pw 2>/dev/null
find /pw -maxdepth 3 -type d | head -25
echo "--- 关键产物 ---"
find /pw -type f -name "6_final.*" -printf "%s\t%p\n" 2>/dev/null | sort -k2
find /pw -type f -name "6_report.json" -printf "%s\t%p\n" 2>/dev/null
find /pw -type f -name "*drc*.rpt" -printf "%s\t%p\n" 2>/dev/null | head
echo "--- report_area / report_checks 是否存在 ---"
find /pw -type f \( -name "report_area*" -o -name "report_checks*" -o -name "*.rpt" \) 2>/dev/null | head -25
' 2>&1
echo
echo "=== GDS 由谁产出：ORFS 6_final 日志里的 streamout 线索 ==="
docker run --rm --network=none -v phase12-work:/pw:ro --entrypoint sh openroad/orfs:latest -c '
f=$(find /pw -type f -path "*6_final*log*" | head -1); echo "log=$f"
[ -n "$f" ] && grep -inE "klayout|gds|stream" "$f" | head -15
' 2>&1
