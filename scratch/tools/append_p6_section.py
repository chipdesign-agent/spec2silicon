"""把 scratch/p6-server-section.md 以 CRLF 追加到 PROGRESS.md 末尾。"""

from pathlib import Path

root = Path(__file__).resolve().parents[2]
section = (root / "scratch" / "p6-server-section.md").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
target = root / "PROGRESS.md"
before = target.read_bytes()
if not before.endswith(b"\r\n"):
    before += b"\r\n"
target.write_bytes(before + section)
print("appended", len(section), "bytes; total", len(before) + len(section))
