#!/usr/bin/env bash
# Phase 9 记账取证：golden sha256 + 原生 status 原文 + 门禁数字。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p9-fields.log
: > "$LOG"
echo "== golden sha256 ==" >> "$LOG"
sha256sum "$REPO/examples/fifo/rtl/fifo.sv" >> "$LOG" 2>&1
git -C "$REPO" status --short examples/fifo/rtl/fifo.sv >> "$LOG" 2>&1
echo "(git status 空 = 未改动)" >> "$LOG"

echo "== native status from prior logs ==" >> "$LOG"
grep -hoE '"status": *"[A-Z]+"|PASS 0 [0-9]+|FAIL 2 [0-9]+' /home/aw/cda-p9-statusfmt.log \
  /home/aw/cda-p9-final.log /home/aw/cda-p9-mutant.log 2>/dev/null | sort | uniq -c >> "$LOG"

echo "== gates ==" >> "$LOG"
grep -E 'passed in|All checks passed|_exit=' /home/aw/cda-p9-gates.log >> "$LOG" 2>&1

echo "== compat size ==" >> "$LOG"
wc -c "$REPO/COMPAT.md" >> "$LOG" 2>&1
grep -n 'Phase 9 环境采集' "$REPO/COMPAT.md" >> "$LOG" 2>&1

echo "== sby files still free of plugin -i slang ==" >> "$LOG"
grep -rn 'plugin -i slang' "$REPO/examples" >> "$LOG" 2>&1
echo "grep_exit=$? (1 = 已无残留)" >> "$LOG"

tail -40 "$LOG"
