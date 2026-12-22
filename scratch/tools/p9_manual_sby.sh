#!/usr/bin/env bash
# Phase 9 第 18 段：在 cda-eda:formal 里手工跑真实 sby（bmc/prove/cover），
# 先证明工具组合本身能给出原生 status，再决定改动面。不覆盖仓库内任何既有文件。
LOG=/home/aw/cda-p9-manual.log
WORK=/home/aw/cda-p9-manual
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
rm -rf "$WORK"
mkdir -p "$WORK/formal" "$WORK/rtl"
cp "$REPO/examples/fifo/rtl/fifo.sv" "$WORK/rtl/fifo.sv"
cp "$REPO/examples/fifo/formal/fifo_sva.sv" "$WORK/formal/fifo_sva.sv"
: > "$LOG"
echo "== inputs ==" >> "$LOG"
sha256sum "$WORK/rtl/fifo.sv" "$WORK/formal/fifo_sva.sv" >> "$LOG" 2>&1

for TASK in fifo_bmc:24 fifo_prove:32 fifo_cover:48; do
  NAME="${TASK%%:*}"
  DEPTH="${TASK##*:}"
  MODE="${NAME##*_}"
  SRC="$WORK/formal/$NAME.sby"
  cat > "$SRC" <<EOF
[options]
mode $MODE
depth $DEPTH

[engines]
smtbmc z3

[script]
read_slang --top fifo -D FORMAL fifo.sv fifo_sva.sv
write_rtlil assertion_inventory.il
prep -top fifo

[files]
fifo.sv ../rtl/fifo.sv
fifo_sva.sv
EOF
  echo "===== $NAME (mode=$MODE depth=$DEPTH) =====" >> "$LOG"
  sed -n '1,40p' "$SRC" >> "$LOG"
  START=$(date -u +%FT%TZ)
  docker run --rm --network=none --user "$(id -u):$(id -g)" \
    -v "$WORK:/work" -w /work/formal cda-eda:formal \
    sby -f "$NAME.sby" >> "$LOG" 2>&1
  echo "sby_exit=$?" >> "$LOG"
  echo "started_at=$START finished_at=$(date -u +%FT%TZ)" >> "$LOG"
  echo "-- status file --" >> "$LOG"
  cat "$WORK/formal/${NAME}/status" >> "$LOG" 2>&1
  echo "-- engine files --" >> "$LOG"
  ls -l "$WORK/formal/${NAME}/engine_0" >> "$LOG" 2>&1
  echo "-- grep Status/induction/Reached --" >> "$LOG"
  grep -E "Status:|induction|Reached cover|timeout|timed out" "$WORK/formal/${NAME}/engine_0/"*.txt >> "$LOG" 2>&1
  echo "-- assertion inventory present? --" >> "$LOG"
  ls -l "$WORK/formal/${NAME}/assertion_inventory.il" >> "$LOG" 2>&1
  echo "-- trace files --" >> "$LOG"
  ls -l "$WORK/formal/${NAME}/" | grep -i trace >> "$LOG" 2>&1
done
echo "MANUAL_DONE" >> "$LOG"
