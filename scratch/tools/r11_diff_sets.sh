#!/usr/bin/env bash
# 严格比对：当前工作树失败集合 vs HEAD 基线失败集合（按 nodeid 求差集）。
# 目的：把"本次修改新增失败数"变成可复算的集合运算，而不是口头结论。
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=/home/aw/.venvs/cda/bin/python

extract() {
  "$PY" - "$@" <<'EOF'
import sys, xml.etree.ElementTree as ET
from pathlib import Path

def nid(case):
    parts = (case.get("classname") or "").split(".")
    fname = ""
    for i, p in enumerate(parts):
        if p.startswith("test_"):
            fname = "/".join(parts[: i + 1]) + ".py"
            break
    return f"{fname}::{case.get('name') or '?'}"

for path in sys.argv[1:]:
    root = ET.parse(Path(path)).getroot()
    suites = [root] if root.tag == "testsuite" else root.iter("testsuite")
    for suite in suites:
        for case in suite.iter("testcase"):
            for child in case:
                if child.tag.lower() in {"failure", "error"}:
                    print(nid(case))
                    break
EOF
}

extract scratch/r11-r0-unit.xml scratch/r11-r1-it.xml scratch/r11-r2-it.xml \
  scratch/r11-r3b-all.xml scratch/r11-r4-it.xml | sort -u > /tmp/r11-cur.txt
extract scratch/r11-head-baseline-unit.xml scratch/r11-head-baseline-it.xml \
  | sort -u > /tmp/r11-base.txt

echo "current failures: $(wc -l < /tmp/r11-cur.txt)"
echo "baseline failures: $(wc -l < /tmp/r11-base.txt)"
echo "--- only in current (i.e. introduced by this change):"
comm -23 /tmp/r11-cur.txt /tmp/r11-base.txt
echo "--- only in baseline (i.e. would be regressions fixed):"
comm -13 /tmp/r11-cur.txt /tmp/r11-base.txt
echo "--- shared (pre-existing at HEAD):"
comm -12 /tmp/r11-cur.txt /tmp/r11-base.txt
