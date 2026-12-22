#!/usr/bin/env bash
# 追查边缘日志里 404 的脏 design id 来源：前端把哪个 id 存进了 localStorage。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/web/src || exit 2

echo "== localStorage 调用点（键名 + 文件行）=="
grep -rn "localStorage" --include=*.ts --include=*.tsx . \
  | grep -v "\.test\." \
  | sed -E 's#^\./##'

echo
echo "== 键名常量定义 =="
grep -rnE "_KEY\s*=|KEYStorage|STORAGE_KEY" --include=*.ts --include=*.tsx . \
  | grep -v "\.test\." \
  | sed -E 's#^\./##'

echo
echo "== 保存最近 design/run id 的位置 =="
grep -rnE "lastDesign|recentDesign|activeDesign|designId.*Storage|rememberWorkspace" \
  --include=*.ts --include=*.tsx . | grep -v "\.test\." | sed -E 's#^\./##'
