#!/bin/bash
# Phase 12 探测第 8 步：sg130g2 平台是否自带完整 LEFDEF map + klayout 可否 apt 取得。
set -u
echo "=== ORFS 镜像内 sg130g2 平台文件（含 .map） ==="
docker run --rm --network=none --entrypoint sh openroad/orfs:latest -c '
P=/OpenROAD-flow-scripts/flow/platforms/ihp-sg13g2
find "$P" -maxdepth 2 -type f -printf "%s\t%p\n" 2>/dev/null | sort -k2 | head -40
echo "--- sg130g2.map 前 25 行（原样） ---"
head -25 "$P/sg130g2.map" 2>&1
echo "--- config.mk 里 TECH_LEF/SC_LEF/LIB/GDS ---"
grep -nE "TECH_LEF|SC_LEF|LIB_FILES|GDS_FILES|EXTRA_LEFS|PLACE_SITE" "$P/config.mk" 2>&1 | head -12
' 2>&1
echo
echo "=== klayout 是否可由 apt 取得（容器内联网，仅查询不安装） ==="
timeout 300 docker run --rm --network=host --entrypoint sh openroad/orfs:latest -c '
apt-get update -qq >/tmp/apt.log 2>&1; tail -3 /tmp/apt.log
apt-cache policy klayout 2>&1 | head -8
echo "--- 备选：sky130 相关包 ---"
apt-cache search --names-only "sky130|skywater" 2>&1 | head -5
' 2>&1
