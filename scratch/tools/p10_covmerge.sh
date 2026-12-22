#!/usr/bin/env bash
# Phase 10 §10.4-3 定性：用 verilator_coverage 原生能力合并同一设计的两套 coverage.dat，
# 并输出 annotate 明细，判断缺口是"测试未触达"还是"结构不可达"。
# 只在容器 /tmp 内写文件，不落仓库。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
DES=${1:?design}
A=${2:?run dir A}
B=${3:?run dir B}
docker run --rm --network=none -v "$REPO":/repo:ro cda-eda:6.9 bash -lc "
set -e
mkdir -p /tmp/w && cd /tmp/w
cp /repo/$A/coverage.dat a.dat
cp /repo/$B/coverage.dat b.dat
verilator_coverage a.dat b.dat --write merged.dat
echo '===== native merged summary ($DES: visible + hidden) ====='
verilator_coverage --annotate-min 1 --report summary merged.dat
echo '===== annotate 明细（未触达标记 %）====='
verilator_coverage --annotate ann --annotate-min 1 merged.dat >/dev/null 2>&1 || true
ls ann 2>/dev/null | head
grep -n '^ *%' ann/*$DES*.txt 2>/dev/null | head -30
echo '===== toggle 未触达点（--rank）====='
verilator_coverage --rank merged.dat 2>/dev/null | head -12
"
