#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== G1. 簇外 RunQuery 是什么 ==='
grep -rn --include='*.py' 'RunQuery' app/api/v2/service.py app/api/v3/compat_v2.py app/persistence/run_store.py | head -12

echo
echo '=== G2. app/runtime/run_query.py 顶层符号 ==='
grep -nE '^(class|def) ' app/runtime/run_query.py

echo
echo '=== G3. 这些顶层函数的簇外引用数 ==='
for c in $(grep -oE '^def [a-z_0-9]+' app/runtime/run_query.py | awk '{print $2}'); do
  files=$(grep -rl --include='*.py' "\b$c\b" app | grep -v 'runtime/run_query.py' | tr '\n' ' ')
  printf '  %-24s -> %s\n' "$c" "${files:-（无）}"
done

echo
echo '=== G4. app/sandbox/orchestrator.py 实际类名 ==='
grep -nE '^class ' app/sandbox/orchestrator.py

echo
echo '=== G5. app/models/run_projection.py 顶层符号 + 簇外引用 ==='
for c in $(grep -oE '^(class|def) [A-Za-z_0-9]+' app/models/run_projection.py | awk '{print $2}'); do
  files=$(grep -rl --include='*.py' "\b$c\b" app | grep -v 'models/run_projection.py' | tr '\n' ' ')
  printf '  %-24s -> %s\n' "$c" "${files:-（无）}"
done
