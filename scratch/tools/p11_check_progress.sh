#!/usr/bin/env bash
# Phase 11 记账前核查：PROGRESS.md 结构、行尾风格、appending 源文件是否已入库。
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== PROGRESS.md 最后 12 个二级标题 ==="
grep -n '^## ' PROGRESS.md | tail -12
echo "=== 行尾风格 ==="
python3 - <<'PYEOF'
from pathlib import Path

for name in ("PROGRESS.md", "COMPAT.md", "scratch/tools/p11_progress_append.md"):
    raw = Path(name).read_bytes()
    print(
        f"{name}: bytes={len(raw)} crlf={raw.count(bytes.fromhex('0d0a'))} lf={raw.count(b'\n')}"
    )
PYEOF
