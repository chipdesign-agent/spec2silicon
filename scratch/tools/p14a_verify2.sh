#!/usr/bin/env bash
# 追加后核对 PROGRESS.md 行尾一致性与 git 统计。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
python3 - <<'PY'
import pathlib

d = pathlib.Path("PROGRESS.md").read_bytes()
lf = d.count(b"\n")
crlf = d.count(b"\r\n")
print(f"bytes={len(d)} lf={lf} crlf={crlf} lf_only={lf - crlf}")
print("EOL:", "UNIFORM-CRLF" if lf == crlf else "MIXED")
PY
git --no-pager diff --numstat -- PROGRESS.md | cat
echo "--- 段落尾部 6 行 ---"
tail -6 PROGRESS.md
echo "--- 新段落行数区间 ---"
awk 'BEGIN{ORS=""} /^## Phase 14-a/{print NR": start\n"} END{print NR": end\n"}' PROGRESS.md
