"""把 P6 服务端驱动续页与实机验收的记账段以 CRLF 追加到 PROGRESS.md。"""

from pathlib import Path

root = Path(__file__).resolve().parents[2]
src = root / "scratch" / "tools" / "p6f_progress_section.md"
target = root / "PROGRESS.md"

section = src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
before = target.read_bytes()
if before.endswith(section[:40]):
    raise SystemExit("看起来已经追加过，拒绝重复写入")
if not before.endswith(b"\r\n"):
    before += b"\r\n"
target.write_bytes(before + section)
print("appended", len(section), "bytes; total", len(before) + len(section))
