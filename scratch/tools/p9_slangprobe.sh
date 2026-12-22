#!/usr/bin/env bash
# Phase 9：确认内置 slang 形态下 yosys.slang 探测命令的真实退出码与输出（决定白名单 argv 改法）。
LOG=/home/aw/cda-p9-slangprobe.log
: > "$LOG"
{
  echo "== which yosys =="
  docker run --rm --network=none --entrypoint bash cda-eda:formal -c 'command -v yosys; yosys -V'
  echo "== -Q -T -p \"help read_slang\" =="
  docker run --rm --network=none --entrypoint bash cda-eda:formal -c '
    out=$(yosys -Q -T -p "help read_slang" 2>&1); rc=$?
    echo "rc=$rc"
    echo "bytes=${#out}"
    printf "%s\n" "$out" | head -20
    echo "-- has read_slang: $(printf "%s" "$out" | grep -c read_slang)"
    echo "-- has No such command: $(printf "%s" "$out" | grep -c "No such command")"
    echo "-- has digits: $(printf "%s" "$out" | grep -cE "[0-9]+\.[0-9]+")"
  '
  echo "== -m slang (old plugin form, must fail) =="
  docker run --rm --network=none --entrypoint bash cda-eda:formal -c '
    out=$(yosys -m slang -p "help read_slang" 2>&1); rc=$?
    echo "rc=$rc"; printf "%s\n" "$out" | tail -4
  '
  echo "== versions =="
  docker run --rm --network=none --entrypoint bash cda-eda:formal -c '
    echo "sby: $(sby --version 2>&1)"; echo "z3: $(z3 --version 2>&1)"
    echo "yosys: $(yosys -V 2>&1)"
  '
} >> "$LOG" 2>&1
echo "outer_exit=$?" >> "$LOG"
cat "$LOG"
