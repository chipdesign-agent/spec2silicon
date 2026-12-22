#!/usr/bin/env bash
# Phase 9：ORFS 镜像的形式相关能力（slang 内置/插件、求解器、构建工具）。
LOG=/home/aw/cda-orfs-caps.log
: > "$LOG"
docker run --rm --entrypoint bash openroad/orfs:latest -c '
  Y=/OpenROAD-flow-scripts/tools/install/yosys/bin/yosys
  echo "== yosys -V =="; $Y -V
  echo "== help read_slang (grep) =="; $Y -Q -T -p "help read_slang" 2>&1 | head -8
  echo "== help read_slang rc =="; $Y -Q -T -p "help read_slang" >/dev/null 2>&1; echo "rc=$?"
  echo "== plugin -i slang =="; $Y -Q -T -p "plugin -i slang" 2>&1 | head -3; echo "rc=$?"
  echo "== find slang .so =="; find / -name "*slang*" -maxdepth 7 2>/dev/null | head -10
  echo "== solvers =="; for s in z3 yices-smt2 boolector bitwuzla cvc5; do printf "%s=%s\n" "$s" "$(command -v $s || echo MISSING)"; done
  echo "== build tools =="; for s in cmake g++ make git python3 pip3; do printf "%s=%s\n" "$s" "$(command -v $s || echo MISSING)"; done
  echo "== yosys extra bins =="; ls /OpenROAD-flow-scripts/tools/install/yosys/bin
  echo "== python version =="; python3 -V
  echo "== apt slang pkg? =="; apt-cache policy yosys-slang symbiyosys 2>&1 | head -12
' >> "$LOG" 2>&1
echo "ORFS_CAPS_DONE"
