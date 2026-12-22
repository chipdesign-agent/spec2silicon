#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== J1. K2/K3/K6/K7/K8 是否引用任何 platform_ 表 ==='
for f in app/k8s/__init__.py app/k8s/job_controller.py app/k8s/runtime_adapter.py \
         app/sandbox/runtime_adapter.py app/tools/eda/managed_provider.py \
         app/tools/eda/execution_provider.py app/runtime/run_query.py \
         app/models/run_projection.py app/tools/eda/cli.py app/tools/eda/waveform.py \
         app/tools/eda/formal_environment.py app/security/bootstrap.py app/api/v2/store.py \
         app/design/intake.py app/tools/eda/tool_adapter.py app/tools/eda/asic_impl.py \
         app/tools/eda/fpga_impl.py app/tools/eda/synthesis_commercial.py \
         app/tools/eda/synthesis_profiles.py; do
  n=$(grep -oE 'platform_[a-z_]+' "$f" 2>/dev/null | sort -u | tr '\n' ' ')
  printf '  %-42s %s\n' "$f" "${n:-（无表引用）}"
done

echo
echo '=== J2. R5 Provider 树到底指哪些文件（PROGRESS/decisions 原话） ==='
grep -rn -iE 'R5|Provider 树|provider_registry|ProviderRegistry' docs/decisions.md PROGRESS.md 2>/dev/null | head -14

echo
echo '=== J3. 活路径上的 Provider 是谁（与 execution_provider 是否同物） ==='
grep -rn --include='*.py' -E 'class .*Provider' app/tools/eda app/scheduling app/runtime | head -20

echo
echo '=== J4. ExecutionProvider Protocol 是否被活代码实现/使用 ==='
grep -rn --include='*.py' 'ExecutionProvider' app scripts | head -14
