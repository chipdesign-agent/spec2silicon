#!/usr/bin/env bash
# Phase 10 §10.4-3 定性：列出未翻转的具体信号/位（工具原生 coverage.dat + annotate）。
# 把仓库按同一路径挂进容器，annotate 才能找到源码。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
DES=${1:?design}
A=${2:?run dir A}
B=${3:-$A}
docker run --rm --network=none -v "$REPO":"$REPO":ro cda-eda:6.9 bash -lc "
mkdir -p /tmp/w && cd /tmp/w
if [ '$A' = '$B' ]; then cp '$REPO/$A/coverage.dat' m.dat; else
  cp '$REPO/$A/coverage.dat' a.dat; cp '$REPO/$B/coverage.dat' b.dat
  verilator_coverage a.dat b.dat --write m.dat
fi
echo '===== coverage.dat 前 12 行（格式样本）====='
head -12 m.dat
echo '===== 未命中的 toggle 记录（count=0）====='
awk '\$6==0 || \$5==0 {print}' m.dat | grep -i toggle | head -40
echo '===== annotate 未触达明细 ====='
verilator_coverage --annotate ann m.dat >/dev/null 2>&1
ls ann
grep -v '^ *//' ann/* 2>/dev/null | grep -n '%' | head -5
awk '/^%/{print FILENAME\": \"NR\": \"\$0}' ann/* 2>/dev/null | head -40
"
