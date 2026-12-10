#!/usr/bin/env bash
# Read-only tool availability probe for Phase 9/12 gates. No installs, no network.
echo "=== host tools ==="
for t in sby yosys openroad iverilog sv2v verilator cocotb-config make; do
  printf '%s: ' "$t"
  command -v "$t" || echo MISSING
done
echo "=== cda-eda:6.9 image tools ==="
docker run --rm --entrypoint sh cda-eda:6.9 -c 'for t in sby yosys openroad iverilog sv2v verilator; do printf "%s: " "$t"; command -v "$t" || echo MISSING; done'
echo "=== docker images (cda-eda) ==="
docker images --format '{{.Repository}}:{{.Tag}} {{.ID}}' | grep -i cda-eda || echo NONE