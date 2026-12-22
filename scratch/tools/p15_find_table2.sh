#!/usr/bin/env bash
# 全仓找那张表：表头含 Run ID 与 尝试/Attempts/触发。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2

echo "== web/ 下有哪些前端目录 =="
ls -1 web

echo
echo "== 全仓（排除依赖与产物）搜 Run ID 表头 =="
grep -rIn --exclude-dir=node_modules --exclude-dir=.venv --exclude-dir=scratch \
  --exclude-dir=artifacts --exclude-dir=.git --exclude-dir=dist --exclude-dir=__pycache__ \
  --exclude-dir=runs --exclude-dir=out \
  -e 'Run ID' -e '>Actor<' -e '"Trigger"' . 2>/dev/null | head -20

echo
echo "== 中文表头（可能来自 repowiki 之外的界面文案）=="
grep -rIn --exclude-dir=node_modules --exclude-dir=.venv --exclude-dir=scratch \
  --exclude-dir=artifacts --exclude-dir=.git --exclude-dir=dist --exclude-dir=__pycache__ \
  --exclude-dir=.qoder -e '操作者' . 2>/dev/null | head -10
