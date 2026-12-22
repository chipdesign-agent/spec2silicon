#!/usr/bin/env bash
# 定位截图里那张「Run ID / 操作者 / 触发 / 配置 / 尝试 / 状态 / 时间」表出自哪里。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 2

echo "== 全仓（排除 node_modules/.venv/scratch/artifacts）搜表头词 =="
grep -rIl --exclude-dir=node_modules --exclude-dir=.venv --exclude-dir=scratch \
  --exclude-dir=artifacts --exclude-dir=.git --exclude-dir=dist --exclude-dir=__pycache__ \
  -e '操作者' -e '触发' . 2>/dev/null | head -20

echo
echo "== 英文表头可能性 =="
grep -rIn --exclude-dir=node_modules --exclude-dir=.venv --exclude-dir=scratch \
  --exclude-dir=artifacts --exclude-dir=.git --exclude-dir=dist --exclude-dir=__pycache__ \
  -E 'Trigger[^a-z]|Actor' web/src app/api 2>/dev/null | grep -aiE 'th>|header|label|title|"' | head -20
