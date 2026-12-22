#!/usr/bin/env bash
# Phase 9 第 19 段：核对 sby v0.70 原生 status 文件的真实格式与属性库存落点。
LOG=/home/aw/cda-p9-statusfmt.log
WORK=/home/aw/cda-p9-manual
: > "$LOG"
for T in fifo_bmc fifo_prove fifo_cover; do
  echo "===== $T =====" >> "$LOG"
  echo "-- find status --" >> "$LOG"
  find "$WORK/formal/$T" -name status >> "$LOG" 2>&1
  echo "-- cat -A status --" >> "$LOG"
  cat -A "$WORK/formal/$T/status" >> "$LOG" 2>&1
  echo "-- files in task dir --" >> "$LOG"
  ls -1 "$WORK/formal/$T" >> "$LOG" 2>&1
  echo "-- find il --" >> "$LOG"
  find "$WORK/formal/$T" -name "*.il" >> "$LOG" 2>&1
  echo "-- cell counts in il --" >> "$LOG"
  IL=$(find "$WORK/formal/$T" -name assertion_inventory.il | head -1)
  if [ -n "$IL" ]; then
    echo "IL=$IL size=$(stat -c %s "$IL")" >> "$LOG"
    grep -cE '^\s*cell \$' "$IL" >> "$LOG" 2>&1
    grep -oE 'cell \$[a-z]+' "$IL" | sort | uniq -c >> "$LOG" 2>&1
    grep -c 'FLAVOR' "$IL" >> "$LOG" 2>&1
  fi
done
echo "===== sby status writing source =====" >> "$LOG"
docker run --rm --entrypoint bash cda-eda:formal -c '
  S=$(python3 -c "import sby_base,os;print(os.path.dirname(sby_base.__file__))" 2>/dev/null || echo /usr/local/bin)
  echo "sby dir=$S"; ls /usr/local/bin | head -20
  grep -rn "status_file" /opt/sby/sbysrc/*.py | head -20
  grep -rn "def status" /opt/sby/sbysrc/sby_core.py | head
' >> "$LOG" 2>&1
echo "STATUSFMT_DONE" >> "$LOG"
cat "$LOG"
