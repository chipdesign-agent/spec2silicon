#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== H1. 真正的门面符号簇外引用（修正 F1 的错名） ==='
CLUSTER='app/sandbox/|app/k8s/|app/tools/eda/managed_provider|app/tools/eda/execution_provider|app/verification/execution_|app/persistence/execution_infra_|app/runtime/run_query|app/models/run_projection'
for c in ExecutionOrchestrator ExecutionContract ExecutionResult RunQueryService \
         MySqlRunSource EnterpriseRunSource RunProjection RunLifecycle VerdictSource; do
  files=$(grep -rl --include='*.py' "\b$c\b" app scripts 2>/dev/null | tr '\n' ' ')
  outside=$(echo "$files" | tr ' ' '\n' | grep -vE "$CLUSTER" | grep -v '^$' | tr '\n' ' ')
  printf '  %-24s 簇外: %s\n' "$c" "${outside:-（无 → 全在簇内）}"
done

echo
echo '=== H2. run_projection / run_query 是否被 v3 API 的任何端点用到 ==='
grep -rn --include='*.py' 'run_projection\|run_query\|RunQueryService' app/api | head -10
echo '  （空 = v3 未使用）'

echo
echo '=== H3. v3 的运行查询实际走哪里 ==='
grep -rn --include='*.py' 'from app\.' app/api/v3/runs.py 2>/dev/null | head -12 || ls app/api/v3/ | head -30
