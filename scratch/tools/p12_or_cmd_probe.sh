#!/bin/bash
# 取证：OpenROAD 26Q4（-no_init）里 collection/all_inputs 等命令的真实可用性。
set -uo pipefail
WORK=$(mktemp -d /tmp/p12-or-fmt.XXXXXX)
cd "$WORK"
echo "work=$WORK"
cat > probe.tcl <<'TCL'
puts "CMD_collection: [info commands *collection*]"
puts "CMD_all_inputs: [info commands all_inputs]"
puts "CMD_all_outputs: [info commands all_outputs]"
catch {help all_inputs} e1; puts "HELP_all_inputs: $e1"
catch {help remove_from_collection} e2; puts "HELP_remove: $e2"
catch {all_inputs} e3; puts "CALL_all_inputs: $e3"
TCL
docker run --rm -v "$WORK":/w -w /w --entrypoint sh cda-eda:phase12-demo \
  -c 'openroad -no_init -exit -threads 1 probe.tcl 2>&1 | tail -30'
echo "rc=$?"
