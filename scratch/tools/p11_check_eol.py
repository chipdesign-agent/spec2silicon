"""复核 PROGRESS.md 追加后的行尾与结构（避免 CRLF/LF 混用）。"""
from pathlib import Path

raw = Path("PROGRESS.md").read_bytes()
lf = raw.count(b"\n")
crlf = raw.count(b"\r\n")
print(f"bytes={len(raw)} lf={lf} crlf={crlf} bare_lf={lf - crlf}")
lines = raw.splitlines()
print(f"lines={len(lines)}")
print("--- tail 6 (repr) ---")
for line in lines[-6:]:
    print(repr(line[:90]))
print("--- boundary (3655..3660) ---")
for index in range(3652, min(3662, len(lines))):
    print(index + 1, repr(lines[index][:70]))
