#!/usr/bin/env bash
# 本轮删除/变更的规模口径
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
echo "=== 已删除文件在 HEAD 的行数 ==="
for f in app/agent/import_guard.py app/agent/input_view.py tests/unit/test_import_guard.py tests/unit/test_input_view.py; do
  printf '%-40s %s\n' "$f" "$(git show HEAD:$f | wc -l)"
done
echo "=== 工作树 diff --stat（不含 scratch） ==="
git diff --stat -- app tests docs PROGRESS.md | tail -20
echo "=== 未跟踪的新文件 ==="
git ls-files --others --exclude-standard -- tests app docs | head
echo "=== execution_infra_store 三处 ensure 现状 ==="
grep -n '_db.ensure' app/persistence/execution_infra_store.py
