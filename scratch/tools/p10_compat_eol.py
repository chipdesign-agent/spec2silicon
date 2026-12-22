"""检查 COMPAT.md 各段的行尾，决定插入时用什么 EOL（该文件本身是混行尾）。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
lines = (ROOT / "COMPAT.md").read_bytes().split(b"\n")
for idx in range(420, 505):
    raw = lines[idx]
    tag = "CRLF" if raw.endswith(b"\r") else "LF  "
    txt = raw.rstrip(b"\r").decode("utf-8", "replace")[:60]
    if idx in (427, 428, 452, 460, 470, 473, 474, 475, 476, 499, 500):
        print(f"{idx + 1:>4} {tag} {txt}")
print("--- 全局 ---")
body = b"\n".join(lines)
crlf = body.count(b"\r\n")
print(f"CRLF={crlf} total_lines={len(lines) - 1}")
per_block = {}
for i, raw in enumerate(lines):
    kind = "crlf" if raw.endswith(b"\r") else "lf"
    per_block.setdefault(kind, []).append(i + 1)
for kind, rows in per_block.items():
    print(f"{kind}: n={len(rows)} first={rows[0]} last={rows[-1]}")
