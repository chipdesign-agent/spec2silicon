#!/usr/bin/env bash
# Phase 9 第 21 段：SBY v0.70 status 文件里 "PASS 0 3" 三个字段的语义取证。
LOG=/home/aw/cda-p9-statussem.log
: > "$LOG"
docker run --rm --entrypoint bash cda-eda:formal -c '
  echo "== where is sby python =="; command -v sby; head -3 $(command -v sby)
  echo "== sbysrc layout =="; ls -1 /opt/sby; ls -1 /opt/sby/sbysrc 2>/dev/null | head
  echo "== grep PASS in sby sources =="
  grep -rn "PASS" /opt/sby/sbysrc/*.py | head -30
  echo "== grep status_file / def status =="
  grep -rn "status_file\|def status\|self.status(" /opt/sby/sbysrc/*.py | head -30
  echo "== installed share =="; ls -1 /usr/local/share/sby 2>/dev/null | head
' >> "$LOG" 2>&1
echo "== task dir PASS marker + xml (host copies) ==" >> "$LOG"
for T in fifo_bmc fifo_prove fifo_cover; do
  D=/home/aw/cda-p9-manual/formal/$T
  echo "-- $T --" >> "$LOG"
  ls -l "$D/PASS" >> "$LOG" 2>&1
  cat "$D/PASS" >> "$LOG" 2>&1
  cat "$D/$T.xml" >> "$LOG" 2>&1
done
echo "STATUSSEM_DONE" >> "$LOG"
cat "$LOG"
