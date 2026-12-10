#!/usr/bin/env bash
# 生成 P2 取证用的导入 ZIP：以 examples/fifo/rtl/fifo.sv 为基线做真实改动，另加一个头文件。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
"$HOME/.venvs/cda/bin/python" - <<'PY'
import zipfile
from pathlib import Path

src = Path("examples/fifo/rtl/fifo.sv")
assert src.read_bytes().hex() or True
text = src.open("r", encoding="utf-8", newline="").read()
# 与基线保持同一种行尾，否则 Monaco 会显示整篇伪差异。
sep = "\r\n" if "\r\n" in text else "\n"
lines = text.split(sep)

# 1) 顶部新增两行注释（纯新增）
lines.insert(0, "// p2-ide rev2 probe: imported through the ZIP flow.")
lines.insert(1, "// Not a functional change; only used to render a real side-by-side diff.")
# 2) 修改模块声明行（1 改）
for i, ln in enumerate(lines):
    if ln.strip().startswith("module fifo"):
        lines[i] = ln.rstrip() + " // touched by p2 import"
        break
# 3) 删除第一个空行（1 删）
for i, ln in enumerate(lines):
    if ln.strip() == "":
        del lines[i]
        break

modified = sep.join(lines)
header = (
    "// p2-ide: header added by the import flow.\n"
    "`timescale 1ns / 1ps\n"
).replace("\n", sep)

out = Path("scratch/p2-import")
out.mkdir(parents=True, exist_ok=True)
zip_path = out / "p2-rev2.zip"
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
    zf.writestr("rtl/fifo.sv", modified)
    zf.writestr("rtl/p2_defs.svh", header)

print("baseline_lines", len(lines) - 2, "modified_bytes", len(modified.encode()))
print("zip", zip_path, zip_path.stat().st_size, "bytes")
import hashlib
print("modified_sha256", hashlib.sha256(modified.encode()).hexdigest())
print("baseline_sha256", hashlib.sha256(text.encode()).hexdigest())
PY
