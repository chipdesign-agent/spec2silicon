#!/usr/bin/env bash
# 盘点本轮未收口的项：git 状态分区计数、ruff 既有错误、后端产物正文端点缺口。
set -uo pipefail
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo "=== HEAD ==="
git --no-pager log -1 --oneline | cat
git rev-parse --abbrev-ref HEAD

echo "=== 工作区状态（按区域计数） ==="
git status --porcelain | awk '{print $1}' | sort | uniq -c

for area in app scripts tests web docs bench examples; do
  n=$(git status --porcelain -- "$area" | wc -l)
  echo "  $area: $n"
done
echo "  根目录 *.md: $(git status --porcelain -- '*.md' | wc -l)"

echo "=== web/src 未跟踪文件 ==="
git status --porcelain --untracked-files=all -- web/src | grep '^??' | sed 's/^?? /  /'

echo "=== 后端是否已有产物正文端点 ==="
grep -rn "orfs-runs" app/api/v3/*.py | sed 's/^/  /'
grep -rn "artifacts/{name}" app/api/v3/*.py | sed 's/^/  /' || echo "  (无 artifacts/{name} 路由)"

echo "=== ruff 既有错误分布（scripts/tests/bench） ==="
~/.venvs/cda/bin/ruff check scripts tests bench examples 2>&1 | tail -4

echo "=== 是否有残留临时容器/卷 ==="
docker ps -a --format '{{.Names}} {{.Status}}' | sed 's/^/  /'
