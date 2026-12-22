#!/usr/bin/env bash
# Phase 10 逐级真实回归：$1=设计名，$2=是否带覆盖率（cov / plain）。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
DES=$1
MODE=${2:-plain}
LOG=/home/aw/cda-p10-${DES}-${MODE}.log
OUT=$REPO/out/p10_${DES}_${MODE}.json
: > "$LOG"
cd "$REPO" || exit 1
PY=/home/aw/.venvs/cda/bin/python
export EDA_ISOLATION=docker
export EDA_DOCKER_IMAGE=cda-eda:6.9
ARGS=(--design "$DES" --seed 20261112 --repeats 3 --json)
[ "$MODE" = cov ] && ARGS+=(--coverage)
[ "$MODE" = assert ] && ARGS+=(--assertions)
echo "== run_ladder ${ARGS[*]} ==" >> "$LOG"
timeout 1700 "$PY" "$REPO/scripts/run_ladder.py" "${ARGS[@]}" > "$OUT" 2>> "$LOG"
echo "ladder_exit=$?" >> "$LOG"
echo "== summary ==" >> "$LOG"
"$PY" "$REPO/scratch/tools/p10_show.py" "p10_${DES}_${MODE}.json" >> "$LOG" 2>&1
echo "show_exit=$?" >> "$LOG"
echo "== leftovers ==" >> "$LOG"
docker ps -a --format '{{.Names}} {{.Status}}' | grep -v 'Up ' >> "$LOG" 2>&1
tail -40 "$LOG"
