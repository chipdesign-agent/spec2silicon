"""检查 PROGRESS.md / COMPAT.md 的行尾构成与字节数（追加前必须先取证，避免把 CRLF 文件写成混行尾）。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for name in ("PROGRESS.md", "COMPAT.md"):
    data = (ROOT / name).read_bytes()
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n")
    nl = data.endswith(b"\n")
    print(f"{name}: bytes={len(data)} CRLF={crlf} LF_total={lf} bare_LF={lf - crlf} "
          f"ends_with_newline={nl}")
