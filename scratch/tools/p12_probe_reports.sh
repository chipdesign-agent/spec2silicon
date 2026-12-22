#!/bin/bash
# 取证：后端真实产出的各报告文件关键行（决定 parse_backend_reports 的正则合同）。
WS=${1:-/home/aw/cda-orfs-work/run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b}
cd "$WS" || exit 1
echo "=== probe_flow.rpt ==="
cat probe_flow.rpt
echo "=== probe_wns.rpt ==="
cat probe_wns.rpt
echo "=== probe_area.rpt ==="
cat probe_area.rpt
echo "=== probe_checks.rpt 头部 ==="
head -20 probe_checks.rpt
echo "=== probe_drc.rpt（存在则前 20 行） ==="
head -20 probe_drc.rpt 2>/dev/null || echo "（无 probe_drc.rpt）"
echo "=== 日志里的 violation 行 ==="
grep -n -i "violation" probe_full.log | tail -10
echo "=== 产物清单 ==="
ls -la probe_* design.def 2>/dev/null
