"""把 PROGRESS.md 恢复为仓库既有的 CRLF 行尾（索引里是 i/crlf，误写成 LF 会整文件 diff）。"""
from pathlib import Path

target = Path("PROGRESS.md")
raw = target.read_bytes()
normalized = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
target.write_bytes(normalized)
lf = normalized.count(b"\n")
crlf = normalized.count(b"\r\n")
print(f"lf={lf} crlf={crlf} bare_lf={lf - crlf}")
