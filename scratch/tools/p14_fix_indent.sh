#!/usr/bin/env bash
# 把 phys.* 段的缩进统一成 2 空格（上一步编辑带进了 4 空格）。
set -eu
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
F=web/src/i18n/I18nContext.tsx
python3 - "$F" <<'PY'
import re
import sys

path = sys.argv[1]
src = open(path, encoding="utf-8").read()
start = src.index("// 物理设计专业视图")
end = src.index("// Design Overview 页")
block = src[start:end]
fixed = re.sub(r"(?m)^ {4}", "  ", block)
fixed = re.sub(r"(?m)^ {3}(?=[^\s])", "  ", fixed)
open(path, "w", encoding="utf-8").write(src[:start] + fixed + src[end:])
print("normalized", len(block), "->", len(fixed))
PY
grep -n '"phys\.' "$F" | head -30
echo "--- block borders ---"
grep -n -B 2 -A 2 '"phys.fingerprint"' "$F"
