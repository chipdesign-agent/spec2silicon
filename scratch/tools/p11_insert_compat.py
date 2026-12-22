"""把 Phase 11 环境实测段插入 COMPAT.md 的 §11 位（§10 与 §12 之间，幂等）。"""
from __future__ import annotations

import sys
from pathlib import Path

TARGET = Path("COMPAT.md")
SOURCE = Path("scratch/tools/p11_compat_append.md")
ANCHOR = "## 12. Phase 12：演示后端工具与 PDK"
MARKER = "## 11. Phase 11 波形与回归环境实测（2026-12-13）"


def main() -> int:
    with TARGET.open(encoding="utf-8", newline="") as handle:
        text = handle.read()
    if MARKER in text:
        print("already_inserted: True（未重复写入）")
        return 0
    if ANCHOR not in text:
        print(f"anchor_missing: {ANCHOR}", file=sys.stderr)
        return 1
    with SOURCE.open(encoding="utf-8", newline="") as handle:
        section = handle.read().replace("\r\n", "\n").strip("\n")
    # 邻域用 CRLF（i/crlf），新段跟随邻域行尾，避免整文件 diff。
    section = section.replace("\n", "\r\n")
    head, _, tail = text.partition(ANCHOR)
    rebuilt = head.rstrip("\r\n") + "\r\n\r\n" + section + "\r\n\r\n" + tail
    with TARGET.open("w", encoding="utf-8", newline="") as handle:
        handle.write(rebuilt)
    with TARGET.open(encoding="utf-8", newline="") as handle:
        after = handle.read()
    raw = TARGET.read_bytes()
    print(f"lines_before={len(text.splitlines())} lines_after={len(after.splitlines())}")
    print(f"marker_present={MARKER in after}")
    print(f"anchor_present={ANCHOR in after}")
    print(f"lf={raw.count(bytes.fromhex('0a'))} crlf={raw.count(bytes.fromhex('0d0a'))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
