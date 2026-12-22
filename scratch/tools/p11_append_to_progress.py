"""把 Phase 11 真实执行段追加到 PROGRESS.md 末尾（幂等：已存在则不动）。"""
from __future__ import annotations

import sys
from pathlib import Path

TARGET = Path("PROGRESS.md")
SOURCE = Path("scratch/tools/p11_progress_append.md")
MARKER = "## Phase 11 真实执行：波形采集、四类回归比对、flaky 检出与基线门禁"


def main() -> int:
    with TARGET.open(encoding="utf-8", newline="") as handle:  # 保留 CRLF，别用 read_text
        text = handle.read()
    if MARKER in text:
        print("already_appended: True（未重复写入）")
        return 0
    with SOURCE.open(encoding="utf-8", newline="") as handle:
        section = handle.read().replace("\r\n", "\n").strip("\n")
    if "\r\n" in text:
        section = section.replace("\n", "\r\n")
    separator = "\r\n\r\n" if "\r\n" in text else "\n\n"
    eol = "\r\n" if "\r\n" in text else "\n"
    base = text.rstrip("\r\n") + separator
    with TARGET.open("w", encoding="utf-8", newline="") as handle:
        handle.write(base + section + eol)
    with TARGET.open(encoding="utf-8", newline="") as handle:
        after = handle.read()
    print(f"lines_before={len(text.splitlines())} lines_after={len(after.splitlines())}")
    print(f"marker_present={MARKER in after}")
    print(f"crlf_kept={after.count(chr(13) + chr(10)) == len(after.splitlines())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
