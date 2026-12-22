"""把 execution-infrastructure-design.md 的 §6 表尾与新增 §7 写入（保持全 CRLF）。

只替换“Environment 注册表兜底”行及其之后的表尾，锚点之前的字节一字未改。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

DOC = Path("docs/architecture/execution-infrastructure-design.md")
TAIL = Path("scratch/tools/infra_doc_tail.md")
MARKER = "| Environment 注册表兜底 | 已修 |"

data = DOC.read_bytes()
marker = MARKER.encode("utf-8")
assert data.count(marker) == 1, "锚点不唯一，先确认再改"
head = data[: data.index(marker)]
assert head.endswith(b"\r\n"), "锚点前不是 CRLF 行尾"

tail = TAIL.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")
DOC.write_bytes(head + tail)

after = DOC.read_bytes()
assert after.startswith(head), "替换破坏了锚点之前的内容"
assert after.count(b"\n") == after.count(b"\r\n"), "写入后出现裸 LF"
print("head bytes:", len(head), "md5:", hashlib.md5(head).hexdigest())
print("after bytes:", len(after), "md5:", hashlib.md5(after).hexdigest())
print("added lines:", after.count(b"\r\n") - head.count(b"\r\n"))
