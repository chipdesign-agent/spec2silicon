#!/usr/bin/env bash
# sby 的 python 依赖 + venv 内原生 z3 是否可独立执行（准备 COPY 进镜像）。
LOG=/home/aw/cda-sby-deps.log
: > "$LOG"
VENV=/home/aw/cda-formal-venv

echo "== sby source imports (top-level) ==" >> "$LOG"
grep -hE "^(import|from) " /home/aw/cda-sby-src/sbysrc/sby*.py | sort -u >> "$LOG"

echo "== z3 binary from z3-solver wheel ==" >> "$LOG"
find "$VENV/lib" -maxdepth 4 -name z3 -type f 2>/dev/null >> "$LOG"
Z3=$(find "$VENV/lib" -maxdepth 4 -name z3 -type f 2>/dev/null | head -1)
echo "Z3=$Z3" >> "$LOG"
ls -l "$Z3" >> "$LOG" 2>&1
file "$Z3" >> "$LOG" 2>&1
"$Z3" --version >> "$LOG" 2>&1
echo "z3_direct_exit=$?" >> "$LOG"
echo "== sha256 ==" >> "$LOG"
sha256sum "$Z3" >> "$LOG" 2>&1
sha256sum "$VENV/bin/z3" >> "$LOG" 2>&1
echo "== venv/bin/z3 type ==" >> "$LOG"
file "$VENV/bin/z3" >> "$LOG" 2>&1
head -c 120 "$VENV/bin/z3" | tr -d '\0' >> "$LOG" 2>&1
echo
echo "DEPS_DONE"
