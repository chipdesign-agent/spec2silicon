"""把 P3 遗留收口一节以 CRLF 追加到 PROGRESS.md。"""

from pathlib import Path

root = Path(__file__).resolve().parents[2]
src = root / "scratch" / "tools" / "p3_progress_section.md"
target = root / "PROGRESS.md"

section = src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
before = target.read_bytes()
if "P3 遗留收口".encode() in before:
    raise SystemExit("该节已存在，拒绝重复写入")
if not before.endswith(b"\r\n"):
    before += b"\r\n"
target.write_bytes(before + section)
print("appended", len(section), "bytes; total", len(before) + len(section))
