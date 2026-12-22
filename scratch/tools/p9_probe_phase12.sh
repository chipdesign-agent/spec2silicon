#!/usr/bin/env bash
# Phase 9：cda-eda:phase12 镜像内 yosys 的真实能力（版本 / slang / smt2）。
LOG=/home/aw/cda-phase12-yosys.log
: > "$LOG"
for img in cda-eda:phase12 cda-eda:6.9; do
  echo "======== $img ========" >> "$LOG"
  docker run --rm --entrypoint sh "$img" -c '
    echo "-- yosys -V --"; yosys -V 2>&1; echo "exit=$?"
    echo "-- which yosys --"; command -v yosys
    echo "-- plugin dir --"; ls /usr/lib/*/yosys/plugins-* /usr/local/lib/yosys/plugins-* 2>&1 | head
    echo "-- -m slang --"; yosys -Q -T -m slang -p "help read_slang" 2>&1 | tail -3; echo "exit=$?"
    echo "-- builtin read_slang --"; yosys -Q -T -p "help read_slang" 2>&1 | tail -3; echo "exit=$?"
    echo "-- os --"; cat /etc/os-release 2>/dev/null | head -3
    echo "-- apt yosys --"; dpkg -l 2>/dev/null | grep -i yosys | head -3
  ' >> "$LOG" 2>&1
done
echo "PHASE12_DONE"
