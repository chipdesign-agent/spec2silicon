#!/usr/bin/env bash
# Phase 10 取证：核对真实 LCOV 报告的分母（不是空报告判 100%）。
A=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/artifacts/regress-67929656007148c093bf35c002ef5055
LOG=/home/aw/cda-p10-lcov.log
: > "$LOG"
for f in "$A/coverage_line/v0001/coverage.info" "$A/coverage_toggle/v0001/toggle.info"; do
  echo "=== $f ($(wc -c < "$f") bytes)" >> "$LOG"
  grep -E '^(SF|LF|LH|BRF|BRH|end_of_record)' "$f" >> "$LOG" 2>&1
done
echo "== 属性：是否含 RTL 文件路径 ==" >> "$LOG"
grep -E '^SF:' "$A/coverage_line/v0001/coverage.info" >> "$LOG" 2>&1
tail -40 "$LOG"
