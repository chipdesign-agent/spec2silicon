"""修 prompt_guard.py docstring 里我带进去的尾随空格与多余空格（保留 CRLF）。"""
from pathlib import Path

p = Path("app/agent/prompt_guard.py")
raw = p.read_bytes().decode("utf-8")
lines = raw.split("\r\n")
fixed = 0
for i, line in enumerate(lines):
    stripped = line.rstrip(" ")
    if stripped != line:
        lines[i] = stripped
        fixed += 1
lines = [ln.replace("返回 findings ；", "返回 findings；") for ln in lines]
p.write_bytes("\r\n".join(lines).encode("utf-8"))
print(f"去除尾随空格行数: {fixed}")

# 复核：不应再有行尾空格，也不应再有 findings 空格
check = p.read_bytes().decode("utf-8").split("\r\n")
bad = [n for n, ln in enumerate(check, 1) if ln != ln.rstrip(" ")]
print("仍有行尾空格的行号:", bad)
print("findings 多余空格残留:", any("findings ；" in ln for ln in check))
