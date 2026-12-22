#!/usr/bin/env bash
# Phase 10 前置探测：五种阶梯设计在真实 Verilator 下能否 elaboration。
# 只做 --lint-only，不生成任何 run 产物；输出全部留在 /home/aw 与 out/。
REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
LOG=/home/aw/cda-p10-lint.log
: > "$LOG"
IMG=cda-eda:6.9
for d in async_fifo apb uart spi axi_lite fifo; do
  echo "===== $d =====" >> "$LOG"
  docker run --rm --network=none -v "$REPO":/repo:ro "$IMG" \
    bash -lc "cd /tmp && verilator --version && verilator --lint-only -sv --timing \
      -Wall -Wno-UNUSED -Wno-UNUSEDSIGNAL -Wno-MULTIDRIVEN \
      --top-module $d /repo/examples/$d/rtl/$d.sv > /tmp/$d.lint 2>&1; echo rc=\$?; head -40 /tmp/$d.lint" \
    >> "$LOG" 2>&1
done
tail -120 "$LOG"
