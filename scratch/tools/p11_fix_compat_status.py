"""修复 §12：找回被 partition 吞掉的“状态：未探测”行，并去掉多余空行。"""
from __future__ import annotations

import re
from pathlib import Path

target = Path("COMPAT.md")
with target.open(encoding="utf-8", newline="") as handle:
    text = handle.read()

heading = "## 12. Phase 12：演示后端工具与 PDK"
status_line = "状态：未探测；版本、输出、镜像 digest、PDK 组合均待实际登记。"
probe_line = "探测项：yosys、openroad、klayout、netlistsvg、pdk、disk。"

if status_line in text:
    print("status_line_present: True（未改动）")
else:
    pattern = re.compile(
        re.escape(heading) + r"(\r?\n)(?:\r?\n)+(?=" + re.escape(probe_line) + r")"
    )
    replacement = heading + r"\1\1" + status_line + r"\1"
    fixed, count = pattern.subn(replacement, text, count=1)
    if count != 1:
        raise SystemExit("未定位到 §12 标题与探测项之间的缝隙，拒绝自动修复")
    with target.open("w", encoding="utf-8", newline="") as handle:
        handle.write(fixed)
    print("status_line_restored: True")

with target.open(encoding="utf-8", newline="") as handle:
    after = handle.read()
index = after.find(heading)
print("--- 修复后 §12 前 6 行 ---")
for line in after[index:].splitlines()[:6]:
    print(repr(line[:80]))
print(f"lines={len(after.splitlines())}")
print(f"heading_count={after.count(heading)}")
print(f"status_count={after.count(status_line)}")
