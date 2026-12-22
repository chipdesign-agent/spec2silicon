#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== M1. prompt_guard 的 API 与调用点（活护栏） ==='
grep -nE '^(class|def) ' app/agent/prompt_guard.py
echo '--- 调用点 ---'
grep -rn --include='*.py' 'guard_untrusted\|InjectionFinding' app scripts | grep -v 'prompt_guard.py' | head -12

echo
echo '=== M2. import_guard.check_source 的语义（是否已被别处取代） ==='
sed -n '1,60p' app/agent/import_guard.py

echo
echo '=== M3. 现役是否有等价的源码/导入校验 ==='
grep -rn --include='*.py' -E 'ALLOWED_IMPORT|allowed_import|import.*whitelist|forbidden' app/agent app/runtime app/security | grep -v import_guard | head -15
