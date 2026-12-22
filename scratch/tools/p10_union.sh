#!/usr/bin/env bash
# Phase 10 §10.4-3：把 visible+hidden 两批 coverage.dat 用 verilator_coverage 原生合并，
# 并集 summary 持久化到 out/p10_union_<design>.txt（此前只在终端看过，未落盘）。
# 用法：p10_union.sh <design> <相对仓库根的 visible run 目录> <相对仓库根的 hidden run 目录>
set -euo pipefail
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
DES=${1:?design}
A=${2:?visible run dir}
B=${3:?hidden run dir}
for d in "$A" "$B"; do
  [ -f "$REPO/$d/coverage.dat" ] || { echo "MISSING coverage.dat in $d"; exit 3; }
done
docker run --rm --network=none -v "$REPO":/repo:ro cda-eda:6.9 bash -lc "
set -e
mkdir -p /tmp/w && cd /tmp/w
cp /repo/$A/coverage.dat a.dat
cp /repo/$B/coverage.dat b.dat
verilator_coverage a.dat b.dat --write merged.dat
echo '# design: $DES'
echo '# visible_run: $A'
echo '# hidden_run:  $B'
echo '# argv: verilator_coverage a.dat b.dat --write merged.dat ; verilator_coverage --annotate-min 1 --report summary merged.dat'
echo '===== native merged summary (visible + hidden union) ====='
verilator_coverage --annotate-min 1 --report summary merged.dat
" | tee "$REPO/out/p10_union_${DES}.txt"
