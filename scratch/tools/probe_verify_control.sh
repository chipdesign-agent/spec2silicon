#!/usr/bin/env bash
# Phase 2 Stage A：核实"表活/码死"假设 + 对不可达结论做对照组复验
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== E1. unified_schema 是否在生产迁移链上（谁 import 它） ==='
grep -rn --include='*.py' 'unified_schema' app scripts | grep -v '^app/persistence/unified_schema.py' | head -12

echo
echo '=== E2. db_profiles 导出的迁移集合 ==='
grep -n -E 'MIGRATIONS|^from|^import' app/persistence/db_profiles.py | head -30

echo
echo '=== E3. 对照组复验：execution_service 的类名/API 是否被 v3 引用 ==='
echo '--- 类名候选 ---'
grep -n --include='*.py' -E '^class ' app/verification/execution_service.py | head -10
echo '--- 这些类名在 app/ 内的其他出现处 ---'
for c in $(grep -oE '^class [A-Za-z_]+' app/verification/execution_service.py | awk '{print $2}'); do
  hits=$(grep -rln --include='*.py' "\b$c\b" app scripts | grep -v execution_service.py | tr '\n' ' ')
  printf '  %-28s <- %s\n' "$c" "${hits:-（仅自身）}"
done

echo
echo '=== E4. 对照组成员：已知可达符号必须命中，否则说明口径有问题 ==='
echo -n '  HostSandboxController 命中文件数: '; grep -rl --include='*.py' 'HostSandboxController' app | wc -l
echo -n '  ManagedDockerExecutor 命中文件数: '; grep -rl --include='*.py' 'ManagedDockerExecutor' app | wc -l
echo -n '  ExecutionService 命中文件数: '; grep -rl --include='*.py' 'ExecutionService' app | wc -l

echo
echo '=== E5. platform_remote_executions 系列表的生产读写方 ==='
grep -rn --include='*.py' 'platform_remote_executions' app | grep -v schema | head -10
