#!/usr/bin/env bash
# Phase 9 能力探测：yowasp-yosys 是否有 slang 前端、read -formal、write_smt2。
LOG=/home/aw/cda-formal-caps.log
: > "$LOG"
export PATH=/home/aw/cda-formal-venv/bin:$PATH

run() {
  echo "\$ $*" >> "$LOG"
  "$@" >> "$LOG" 2>&1
  echo "exit=$?" >> "$LOG"
  echo >> "$LOG"
}

run yowasp-yosys -p "help read_slang"
run yowasp-yosys -m slang -p "help read_slang"
run yowasp-yosys -p "help read"
run yowasp-yosys -p "help write_smt2"
run yowasp-yosys -p "version -c"
echo "== pip: does a slang wasm plugin package exist? ==" >> "$LOG"
/home/aw/.local/bin/uv pip install --python /home/aw/cda-formal-venv/bin/python \
  --dry-run yowasp-yosys-slang >> "$LOG" 2>&1
echo "dryrun_slang_exit=$?" >> "$LOG"
echo "CAPS_DONE"
