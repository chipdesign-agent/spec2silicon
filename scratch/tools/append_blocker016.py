"""把 BLOCKER-016 一节以 CRLF 追加到 BLOCKERS.md（该文件本身就是 UTF-8 + CRLF）。"""

from pathlib import Path

root = Path(__file__).resolve().parents[2]
src = root / "scratch" / "tools" / "p3_blocker016_section.md"
target = root / "BLOCKERS.md"

section = src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
before = target.read_bytes()
if b"BLOCKER-016" in before:
    raise SystemExit("BLOCKER-016 已存在，拒绝重复写入")
if not before.endswith(b"\r\n"):
    before += b"\r\n"
target.write_bytes(before + section)
print("appended", len(section), "bytes; total", len(before) + len(section))
