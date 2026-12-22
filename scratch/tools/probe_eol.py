"""只读探测：确认待编辑文档的行尾，避免追加内容时混入另一种换行。"""

from __future__ import annotations

from pathlib import Path

for name in (
    "docs/architecture/execution-infrastructure-design.md",
    "PROGRESS.md",
):
    data = Path(name).read_bytes()
    print(name, "crlf=", data.count(b"\r\n"), "lf=", data.count(b"\n"))
