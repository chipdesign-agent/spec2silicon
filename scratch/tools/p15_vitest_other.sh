#!/usr/bin/env bash
# 另外 4 个红测是否与本次导航改动有关：只看断言/异常首行。
set -uo pipefail
LOG=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/tools/p15-vitest.log

awk '/Failed Tests 5/,0' "$LOG" \
  | grep -aE 'FAIL |AssertionError|TestingLibraryElementError|Error:|expected|→|Unable to find|Cannot read|is not a function' \
  | cut -c1-175 | head -45
