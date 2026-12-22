#!/usr/bin/env bash
# Phase 9：从镜像内真实安装的 yosys-smtbmc 里取 cover/fail 的输出措辞（避免再次照想象的格式写正则）。
LOG=/home/aw/cda-p9-smtbmc-src.log
: > "$LOG"
docker run --rm --network=none --entrypoint bash cda-eda:formal -c '
  P=$(command -v yosys-smtbmc); echo "path=$P"
  echo "== Reached cover lines =="
  grep -n "Reached cover statement" "$P"
  echo "== Reached/Failed assert lines =="
  grep -n "assert statement\|Failed\b" "$P" | head -20
  echo "== Status print lines =="
  grep -n "Status:" "$P" | head -10
  echo "== yosys-witness/abc present =="; command -v yosys-witness yosys-abc
  echo "== sby version file =="; sby --version; head -3 /opt/sby/PINNED_COMMIT
' >> "$LOG" 2>&1
echo "exit=$?" >> "$LOG"
cat "$LOG"
