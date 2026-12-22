#!/usr/bin/env bash
# Phase 10 §10.4-3：各级覆盖率取证，走 Phase 8 既有专用入口 run_coverage.py。
# $1=设计名 $2=expected_tests $3=用例集（visible / hidden）
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
DES=${1:?design}
EXP=${2:-1}
SET=${3:-visible}
LOG=/home/aw/cda-p10-cov-${DES}-${SET}.log
OUTJSON=$REPO/out/p10_cov_${DES}_${SET}.json
: > "$LOG"
cd "$REPO" || exit 1
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
if [ "$SET" = hidden ]; then TB="verification_hidden/${DES}_hidden_test.py"; else TB="verification/${DES}_test.py"; fi
timeout 1600 /home/aw/.venvs/cda/bin/python "$REPO/scripts/run_coverage.py" \
  --example-dir "examples/$DES" --rtl "rtl/$DES.sv" \
  --testbench "$TB" --expected-tests "$EXP" \
  --seed 20261112 --isolation docker > "$OUTJSON" 2>> "$LOG"
echo "cov_exit=$?" >> "$LOG"
head -60 "$OUTJSON" >> "$LOG" 2>&1
# 无论判定是否被严格校验拒收，工具原生 summary.txt 都在运行目录里
RD=$(grep -o 'scratch/run-[0-9A-Za-zT-]*' "$OUTJSON" | head -1)
if [ -n "$RD" ] && [ -f "$REPO/$RD/summary.txt" ]; then
  echo "== run_dir=$RD ($(basename "$RD")) ==" >> "$LOG"
  cat "$REPO/$RD/summary.txt" >> "$LOG"
  echo "== line 报告 LF/LH 与 BRDA 混入情况 ==" >> "$LOG"
  grep -c '^DA:' "$REPO/$RD/coverage.info" >> "$LOG" 2>&1
  grep -c '^BRDA:' "$REPO/$RD/coverage.info" >> "$LOG" 2>&1
  grep -E '^(LF|LH|BRF|BRH):' "$REPO/$RD/coverage.info" >> "$LOG" 2>&1
  echo "== results.xml ==" >> "$LOG"
  head -3 "$REPO/$RD/results.xml" >> "$LOG" 2>&1
fi
tail -40 "$LOG"
