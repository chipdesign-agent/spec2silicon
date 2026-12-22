#!/usr/bin/env bash
# 取 z3 版本真实输出 + orfs 镜像 python 是否具备 sby 依赖（click / sqlite3）。
LOG=/home/aw/cda-z3-check.log
: > "$LOG"
VENV=/home/aw/cda-formal-venv

echo "== host venv z3 ==" >> "$LOG"
"$VENV/bin/z3" --version >> "$LOG" 2>&1
echo "z3_exit=$?" >> "$LOG"

echo "== orfs image python deps ==" >> "$LOG"
docker run --rm --entrypoint bash openroad/orfs:latest -c '
  for p in python3 /usr/bin/python3 /opt/orfs-python/bin/python3; do
    echo "-- $p --"
    $p -V 2>&1
    $p -c "import click; print(\"click\", click.__version__)" 2>&1 | tail -2
    $p -c "import sqlite3; print(\"sqlite3 ok\")" 2>&1 | tail -2
  done
  echo "-- pip3 --"; command -v pip3; pip3 --version 2>&1 | head -1
' >> "$LOG" 2>&1
echo "Z3CHK_DONE"
