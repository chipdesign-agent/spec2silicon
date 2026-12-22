#!/usr/bin/env bash
# Phase 9 探测第 2 段：现有镜像内的形式工具、apt/PyPI 可得性。只读，不安装。
LOG=/home/aw/cda-probe-images.log
: > "$LOG"

echo "== login shell toolcheck (PATH sanity) ==" >> "$LOG"
for t in verilator yosys sby make gcc git uv python3 pip3 docker; do
  printf '%-12s %s\n' "$t" "$(command -v "$t" 2>/dev/null || echo MISSING)" >> "$LOG"
done

echo "== per-image formal tools ==" >> "$LOG"
for img in cda-eda:6.9 cda-eda:phase12 cda-eda:phase12-orfs openroad/orfs:latest cda-eda:unified-frozen-fifo-v6; do
  echo "---- $img ----" >> "$LOG"
  docker run --rm --entrypoint sh "$img" -c \
    'for t in yosys sby smtbmc z3 yices-smt2 boolector bitwuzla yowasp-yosys openroad; do
       if command -v $t >/dev/null 2>&1; then echo "$t FOUND $(command -v $t)"; else echo "$t MISSING"; fi
     done' >> "$LOG" 2>&1
done

echo "== apt cache policy (no install) ==" >> "$LOG"
apt-cache policy yosys symbiyosys z3 solver-utils 2>&1 | head -60 >> "$LOG"

echo "== pypi project existence ==" >> "$LOG"
for p in yowasp-yosys yowasp-sby yowasp-smtbmc symbiyosys z3-solver bitwuzla pysmt; do
  printf '%-16s %s\n' "$p" "$(curl -sS -m 15 -o /dev/null -w '%{http_code}' "https://pypi.org/simple/$p/")" >> "$LOG"
done

echo "== docker hub / ghcr reachability ==" >> "$LOG"
curl -sS -m 15 -o /dev/null -w 'hub_registry=%{http_code}\n' https://registry-1.docker.io/v2/ >> "$LOG" 2>&1
curl -sS -m 15 -o /dev/null -w 'ghcr=%{http_code}\n' https://ghcr.io/v2/ >> "$LOG" 2>&1

echo "PROBE_IMAGES_DONE"
