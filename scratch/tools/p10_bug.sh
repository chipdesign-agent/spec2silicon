#!/usr/bin/env bash
# Phase 10 §10.4-2：注入 bug 必须真失败。$1=设计名 $2=bug 文件名（不含 .sv）
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
DES=${1:?design}
BUG=${2:?bug}
SFX=${3:-}
LOG=/home/aw/cda-p10-bug-${DES}-${BUG}${SFX:+$SFX}.log
OUT=$REPO/out/p10_bug_${DES}_${BUG}${SFX:+$SFX}.json
: > "$LOG"
cd "$REPO" || exit 1
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
BUGPATH=examples/$DES/bugs/$BUG.sv
[ -f "$BUGPATH" ] || { echo "missing $BUGPATH"; exit 3; }
# --rtl 的路径相对 examples/<design>/ 解析（见 app/regression/service.py select_cases）
echo "== run_ladder --design $DES --rtl $DES=bugs/$BUG.sv (visible+hidden, repeats 3) ==" >> "$LOG"
timeout 1600 "$PY" "$REPO/scripts/run_ladder.py" \
  --design "$DES" --rtl "$DES=bugs/$BUG.sv" --seed 20261112 --repeats 3 --json > "$OUT" 2>> "$LOG"
echo "ladder_exit=$?  (1 = blocked，即存在未通过行)" >> "$LOG"
"$PY" "$REPO/scratch/tools/p10_show.py" "p10_bug_${DES}_${BUG}${SFX:+$SFX}.json" >> "$LOG" 2>&1
tail -25 "$LOG"
