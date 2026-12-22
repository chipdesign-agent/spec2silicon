#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== K1. app/sandbox/runtime_adapter.py 的 import（决定 k8s 能否重新挂到活链） ==='
sed -n '1,40p' app/sandbox/runtime_adapter.py | grep -n '^from\|^import'
echo
echo '=== K1b. 它是否依赖 SandboxInstance / SandboxLeaseStore ==='
grep -n 'SandboxInstance\|SandboxLease\|instance\b' app/sandbox/runtime_adapter.py | head -12

echo
echo '=== K2. app/k8s/*.py 的 import 面 ==='
for f in app/k8s/__init__.py app/k8s/job_controller.py app/k8s/runtime_adapter.py; do
  echo "--- $f ---"
  grep -n '^from app\.\|^import app\.\|^from \.' "$f" | head -15
done

echo
echo '=== K3. managed_provider 的 import 面 ==='
grep -n '^from app\.\|^from \.' app/tools/eda/managed_provider.py | head -12

echo
echo '=== K4. 活的 controller 契约长什么样（k8s 若要复用应对齐这个） ==='
grep -nE '^(class|    def )' app/sandbox/controller.py | head -30

echo
echo '=== K5. 现役执行器契约 ==='
grep -nE '^(class|    def )' app/sandbox/executor.py | head -20
