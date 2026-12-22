#!/usr/bin/env bash
# 把 Phase 14-a 清理段落按 PROGRESS.md 现有行尾追加（幂等：已存在则不重复追加）。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
python3 - <<'PY'
from pathlib import Path

main = Path("PROGRESS.md")
data = main.read_bytes()
total = data.count(b"\n")
crlf = data.count(b"\r\n")
print(f"PROGRESS.md: lines={total} crlf={crlf} lf_only={total - crlf}")

marker = "## Phase 14-a 收尾：中间生成物清理".encode()
if marker in data:
    raise SystemExit("SKIP: 该段落已在 PROGRESS.md 中，不重复追加")

section = Path("scratch/tools/p14a_progress_section.md")
raw = section.read_bytes()
if not raw:
    raise SystemExit("section file is empty")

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
grep -n '^## Phase 1[34]' PROGRESS.md | tail -6
