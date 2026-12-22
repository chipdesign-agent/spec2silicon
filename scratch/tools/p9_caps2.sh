#!/usr/bin/env bash
# Phase 9 能力探测第 2 段：plugin -i slang 在 yowasp 下的真实行为、read -formal、write_smt2。
LOG=/home/aw/cda-formal-caps2.log
: > "$LOG"
export PATH=/home/aw/cda-formal-venv/bin:$PATH
WORK=/home/aw/cda-caps-work
mkdir -p "$WORK"
cd "$WORK" || exit 1

run() {
  echo "\$ $*" >> "$LOG"
  "$@" >> "$LOG" 2>&1
  echo "exit=$?" >> "$LOG"
  echo >> "$LOG"
}

run yowasp-yosys -Q -T -p "plugin -i slang; help read_slang"
run yowasp-yosys -Q -T -p "help read"
run yowasp-yosys -Q -T -p "help write_smt2"
run yowasp-yosys -Q -T -p "help plugin"

# 用仓库里的 FIFO RTL + SVA 做一次真实的 slang 读取与 smt2 导出（不经过 sby，只验证前端）
cp /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/examples/fifo/rtl/fifo.sv .
cp /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/examples/fifo/formal/fifo_sva.sv .
run yowasp-yosys -Q -T -p "plugin -i slang; read_slang --top fifo -D FORMAL fifo.sv fifo_sva.sv; prep -top fifo; write_smt2 fifo.smt2"
echo "== smt2 output size ==" >> "$LOG"
ls -l fifo.smt2 >> "$LOG" 2>&1
grep -c "assert" fifo.smt2 >> "$LOG" 2>&1
echo "CAPS2_DONE"
