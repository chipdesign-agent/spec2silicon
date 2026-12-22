#!/usr/bin/env bash
# Phase 10 §10.4-3 定性：按信号聚合未命中的 toggle 点（只读容器内 /tmp）。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
A=${1:?run dir A}
B=${2:-$A}
docker run --rm --network=none -v "$REPO":"$REPO":ro cda-eda:6.9 bash -lc "
mkdir -p /tmp/w && cd /tmp/w
if [ '$A' = '$B' ]; then cp '$REPO/$A/coverage.dat' m.dat; else
  cp '$REPO/$A/coverage.dat' a.dat; cp '$REPO/$B/coverage.dat' b.dat
  verilator_coverage a.dat b.dat --write m.dat
fi
echo '===== 总点数 / 未命中点数 ====='
grep -c \"^C \" m.dat
grep \"^C \" m.dat | grep -c ' 0\$'
echo '===== 未命中 toggle 点按信号聚合 ====='
grep ' 0\$' m.dat | grep -o 'toggle/[^ ]*' | sed 's|toggle/||' | sed 's|\[[0-9]*\]|[]|' | sort | uniq -c | sort -rn
echo '===== annotate 未触达行 ====='
verilator_coverage --annotate ann m.dat >/dev/null 2>&1
grep -n '^ *%' ann/* 2>/dev/null | head -20
"
