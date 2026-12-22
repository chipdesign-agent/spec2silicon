#!/usr/bin/env bash
# 修副作用：缩进/编辑脚本把原本 CRLF 的文件写成了混合或纯 LF，
# 导致 git diff 出现整文件重写。这里把受影响文件按 HEAD 的行尾统一回来。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
python3 - <<'PY'
import subprocess
from pathlib import Path

files = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
paths = []
for line in files.splitlines():
    path = line[3:].strip()
    if path.startswith("web/src/") and (path.endswith(".ts") or path.endswith(".tsx") or path.endswith(".css")):
        paths.append(path)

for path in paths:
    try:
        head = subprocess.run(["git", "show", f"HEAD:{path}"], capture_output=True, check=True).stdout
    except subprocess.CalledProcessError:
        continue  # 新文件：保持工作区现状
    was_crlf = head.count(b"\r\n") > head.count(b"\n") / 2
    data = Path(path).read_bytes()
    lf_only = b"\r" not in data
    mixed = 0 < data.count(b"\r\n") < data.count(b"\n")
    if was_crlf and (lf_only or mixed):
        Path(path).write_bytes(data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        print(f"restored CRLF: {path}")
    elif not was_crlf and mixed:
        Path(path).write_bytes(data.replace(b"\r\n", b"\n"))
        print(f"normalized LF: {path}")
PY
echo "=== diff stat after ==="
git diff --stat -- web/src | tail -20
