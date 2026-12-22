#!/usr/bin/env bash
# 构建 slang 插件的可行性探测（orfs 镜像内是否有 yosys 头文件 / 构建链）。
LOG=/home/aw/cda-slang-build-feasibility.log
: > "$LOG"
docker run --rm --entrypoint bash openroad/orfs:latest -c '
  export PATH=/OpenROAD-flow-scripts/tools/install/yosys/bin:$PATH
  echo "== yosys-config =="; yosys-config --version 2>&1 | head -2
  echo "--cxxflags--"; yosys-config --cxxflags 2>&1 | head -3
  echo "--ldflags--"; yosys-config --ldflags 2>&1 | head -3
  echo "--datdir--"; yosys-config --datdir 2>&1
  echo "== headers =="; ls /OpenROAD-flow-scripts/tools/install/yosys/include/yosys 2>&1 | head -8
  test -f /OpenROAD-flow-scripts/tools/install/yosys/include/yosys/yosys.h && echo HEADER_OK || echo HEADER_MISSING
  echo "== git/cmake/ninja =="; command -v git cmake ninja make
  echo "== git version =="; git --version
  echo "== sby reachable via git? (ls-remote, 30s) =="
  timeout 30 git ls-remote --heads https://github.com/povik/yosys-slang 2>&1 | head -3
  echo "lsremote_rc=$?"
' >> "$LOG" 2>&1
echo "FEAS_DONE"
