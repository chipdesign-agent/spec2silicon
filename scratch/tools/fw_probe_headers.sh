#!/usr/bin/env bash
# Compare module headers: enhanced golden RTL vs existing bug samples.
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
for d in fifo apb axi_lite; do
  echo "===== $d enhanced golden ====="
  sed -n '1,24p' examples/$d/verification_packages/enhanced_v1/rtl/$d.sv
  echo
  echo "----- $d bug samples headers -----"
  for f in examples/$d/bugs/*.sv; do
    echo "## $f"
    grep -n "module $d" -A 16 "$f" | head -20
    echo
  done
done
