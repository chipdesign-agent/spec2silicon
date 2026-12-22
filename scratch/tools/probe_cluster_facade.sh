#!/usr/bin/env bash
# Phase 2 Stage A：死簇对外门面符号的生产引用（含对照组基准）
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== F0. 对照组基准（已知活符号必须有多文件命中） ==='
for c in HostSandboxController ManagedDockerExecutor ExecutionStore; do
  n=$(grep -rl --include='*.py' "\b$c\b" app 2>/dev/null | wc -l)
  printf '  %-26s app 命中文件数 = %s\n' "$c" "$n"
done

echo
echo '=== F1. 死簇门面符号：命中文件 + 簇外命中 ==='
CLUSTER='app/sandbox/(leases|orchestrat|cleanup|instance|lifecycle|runtime_adapter|__init__)|app/k8s/|app/tools/eda/managed_provider|app/verification/execution_|app/persistence/execution_infra_store|app/tools/eda/execution_provider|app/runtime/run_query|app/models/run_projection'
for c in SandboxOrchestrator OrchestratingExecutor SandboxLeaseStore MySQLSandboxLeaseStore \
         SandboxInstance CleanupManager ManagedExecutionProvider K8sJobController \
         ExecutionLease RemoteExecutionService RunQuery FencingDecision; do
  files=$(grep -rl --include='*.py' "\b$c\b" app 2>/dev/null | tr '\n' ' ')
  n=$(echo "$files" | wc -w)
  outside=$(echo "$files" | tr ' ' '\n' | grep -vE "$CLUSTER" | grep -v '^$' | tr '\n' ' ')
  printf '  %-26s n=%-2s 簇外: %s\n' "$c" "$n" "${outside:-（无 → 全在簇内）}"
done

echo
echo '=== F2. 是否有 env 变量/compose 配置能启用这些后端 ==='
grep -rn -iE 'orchestrat|k8s|managed_provider|sandbox_backend|EXECUTION_BACKEND|KUBECONFIG' \
  .env.example docker/app.compose.yml app/api/v3/config.py 2>/dev/null | head -15
echo '  （以上为空即表示没有配置开关能接线）'

echo
echo '=== F3. tests 侧覆盖这些死簇的测试文件与数量 ==='
for f in test_sandbox_leases test_orchestrator_integration test_cleanup_manager \
         test_sandbox_lifecycle test_orchestrating_executor test_k8s_control \
         test_runtime_adapter test_execution_provider test_execution_models \
         test_execution_service test_run_query_4a test_tool_adapter; do
  p=$(ls tests/unit/$f.py tests/integration/$f.py 2>/dev/null | head -1)
  if [ -n "$p" ]; then
    printf '  %-34s %s 行, %s 个 test 函数\n' "$f" "$(wc -l < "$p")" "$(grep -c '^def test_\|^    def test_' "$p")"
  else
    printf '  %-34s （未找到）\n' "$f"
  fi
done
