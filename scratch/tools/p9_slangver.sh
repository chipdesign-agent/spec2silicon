#!/usr/bin/env bash
# Phase 9：为 bundle 版本表找一条真实、单行、能标识 slang 前端身份的探测输出。
LOG=/home/aw/cda-p9-slangver.log
: > "$LOG"
docker run --rm --network=none --entrypoint bash cda-eda:formal -c '
  echo "== command -v slang =="; command -v slang || echo MISSING
  echo "== find slang bins =="; ls /usr/local/bin | grep -i slang; ls /OpenROAD-flow-scripts/tools/install | grep -i slang
  echo "== try slang --version =="; slang --version 2>&1 | head -3
  echo "== yosys -V =="; yosys -V
  echo "== yosys -Q -T -p version -c =="; yosys -Q -T -p "version -c" 2>&1 | head -5
  echo "== help read_slang first line =="; yosys -Q -T -p "help read_slang" 2>&1 | sed -n "1,4p"
  echo "== lines count =="; yosys -Q -T -p "help read_slang" 2>&1 | wc -l
' >> "$LOG" 2>&1
echo "exit=$?" >> "$LOG"
cat "$LOG"
