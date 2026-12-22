"""把 Stage B 的进度小节**追加**到 PROGRESS.md（只追加，不改历史行）。

PROGRESS.md 全文件是 CRLF（2329 个 CRLF、无裸 LF），直接用通用编辑工具写入会混入 LF。
这里按字节追加并把新增块统一成 CRLF，同时校验「原有字节一字未改」。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

BLOCK = Path("scratch/tools/fw_progress_append.md")
TARGET = Path("PROGRESS.md")

block = BLOCK.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
before = TARGET.read_bytes()
assert before.endswith(b"\r\n"), "PROGRESS.md 末尾不是 CRLF，先确认再追加"
assert b"\n" not in before.replace(b"\r\n", b""), "PROGRESS.md 存在裸 LF，先确认再追加"

payload = before + block.encode("utf-8")
TARGET.write_bytes(payload)
after = TARGET.read_bytes()

assert after.startswith(before), "追加破坏了原有内容"
assert after.count(b"\n") == after.count(b"\r\n"), "追加后出现裸 LF"
print("before bytes:", len(before), "md5:", hashlib.md5(before).hexdigest())
print("after  bytes:", len(after), "md5:", hashlib.md5(after).hexdigest())
print("added lines:", after.count(b"\r\n") - before.count(b"\r\n"))
print("prefix preserved:", after[: len(before)] == before)
