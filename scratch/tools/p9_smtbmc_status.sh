#!/usr/bin/env bash
# Phase 9：确认 smtbmc 的 retstatus 取值集合（决定 FAIL 判读要读哪条原生措辞）。
LOG=/home/aw/cda-p9-smtbmc-status.log
: > "$LOG"
docker run --rm --network=none --entrypoint bash cda-eda:formal -c '
  P=/usr/local/bin/yosys-smtbmc
  echo "== retstatus assignments =="
  grep -n "retstatus" "$P"
  echo "== print_msg wording =="
  grep -n 'print_msg("' "$P" | head -40
  echo "== context 2165-2190 =="
  sed -n "2165,2190p" "$P"
' >> "$LOG" 2>&1
echo "exit=$?" >> "$LOG"
cat "$LOG"
