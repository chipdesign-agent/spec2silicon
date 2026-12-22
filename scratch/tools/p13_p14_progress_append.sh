#!/usr/bin/env bash
# 把记账段落按 PROGRESS.md 现有行尾追加，避免同一文件出现混合行尾。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
python3 - <<'PY'
from pathlib import Path

main = Path("PROGRESS.md")
data = main.read_bytes()
total = data.count(b"\n")
crlf = data.count(b"\r\n")
print(f"PROGRESS.md: lines={total} crlf={crlf} lf_only={total - crlf}")

section = Path("scratch/tools/p14_progress_section.md")
raw = section.read_bytes()
if not raw:
    raise SystemExit("section file is empty")

# 主文件以哪种行尾为主，段落就统一成哪种。
if crlf > total / 2:
    normalized = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    mode = "CRLF"
else:
    normalized = raw.replace(b"\r\n", b"\n")
    mode = "LF"

tail = b"" if data.endswith(b"\n") else b"\n"
main.write_bytes(data + tail + normalized)
print(f"appended {mode} section: +{normalized.count(chr(10).encode())} lines")
PY
wc -l PROGRESS.md
tail -3 PROGRESS.md
