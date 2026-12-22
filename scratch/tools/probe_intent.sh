#!/usr/bin/env bash
# Phase 2 Stage A：未接线集群的"意图"取证 —— 是计划待接还是废弃设计？
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== B1. 谁 import 这 7 个 sandbox 岛 + k8s + managed/execution_provider + execution_infra_store ==='
for m in sandbox.leases sandbox.lifecycle sandbox.instance sandbox.cleanup sandbox.orchestrator \
         sandbox.orchestrating_executor sandbox.runtime_adapter k8s \
         tools.eda.managed_provider tools.eda.execution_provider \
         persistence.execution_infra_store verification.execution_store \
         verification.execution_service verification.execution_models runtime.run_query \
         tools.eda.tool_adapter tools.eda.cli tools.eda.waveform tools.eda.formal_environment \
         tools.eda.synthesis_commercial tools.eda.synthesis_profiles \
         tools.eda.asic_impl tools.eda.fpga_impl security.bootstrap \
         models.run_projection api.v2.store design.intake; do
  n=$(grep -rln --include='*.py' "from app\.$m import\|from app\.$m\.\|import app\.$m" app scripts tests bench 2>/dev/null | tr '\n' ' ')
  printf '%-42s <- %s\n' "$m" "${n:-（无任何导入方）}"
done

echo
echo '=== B2. PROGRESS.md 里对这些子系统的原话（判断计划/废弃） ==='
for k in k8s managed_provider execution_infra_store orchestrat SandboxLease execution_provider tool_adapter run_query Phase.6 Phase.7; do
  echo "--- $k ---"
  grep -n "$k" PROGRESS.md 2>/dev/null | head -6
done

echo
echo '=== B3. docs/decisions.md / tech-debt.md / plan-extended-phases.md 里的裁决 ==='
grep -n -e 'k8s' -e 'managed_provider' -e 'execution_infra_store' -e 'orchestrat' -e 'SandboxLease' \
     -e 'execution_provider' -e 'run_query' -e '第二后端' -e '未接线' -e 'Phase 6' -e 'Phase 7' \
     docs/decisions.md docs/tech-debt.md docs/plan-extended-phases.md BLOCKERS.md 2>/dev/null | head -40
