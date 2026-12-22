#!/bin/bash
# 取证：wns/checks/drc/日志的真实文本与行结构（决定 parse_backend_reports 合同）。
WS=${1:-/home/aw/cda-orfs-work/run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b}
cd "$WS" || exit 1
echo "=== probe_wns.rpt (cat -A) ==="
cat -A probe_wns.rpt
echo "=== probe_checks.rpt 前 8 行 ==="
head -8 probe_checks.rpt
echo "=== probe_checks.rpt 中所有 slack 行 ==="
grep -n -i "slack" probe_checks.rpt | head -10
echo "=== probe_drc.rpt 字节数 ==="
wc -c probe_drc.rpt
echo "=== 日志 violations 行 ==="
grep -n -i "violations" probe_full.log | tail -6
echo "=== 日志 SPECIAL 行 ==="
grep -n "SPECIAL" probe_full.log | head -5
echo "=== 日志 Design area 行 ==="
grep -n "Design area" probe_full.log | head -5
