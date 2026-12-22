#!/bin/bash
# 取证：OpenROAD 26Q4 中处理 net 信号类型 / special net 的真实可用命令。
set -uo pipefail
WORK=$(mktemp -d /tmp/p12-or-net.XXXXXX)
cd "$WORK"
cat > probe.tcl <<'TCL'
foreach pat {*net_type* *special* *signal_type* *global_connection*} {
  puts "$pat -> [info commands $pat]"
}
catch {help net_types} e1; puts "HELP net_types: $e1"
catch {help make_special_net} e2; puts "HELP make_special_net: $e2"
catch {help add_global_connection} e3; puts "HELP add_global_connection: $e3"
TCL
docker run --rm -v "$WORK":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'openroad -no_init -exit -threads 1 probe.tcl 2>&1 | tail -45'
echo "rc=$?"
