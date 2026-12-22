#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== W1. 谁调用 verify_dependencies（判定影响面） ==='
grep -rn --include='*.py' 'verify_dependencies\|rebind_candidate' app scripts | grep -v 'dependencies.py:' | head -12

echo
echo '=== W2. 持久化的 verification_digest 存在哪 ==='
grep -rn --include='*.py' 'verification_digest' app/persistence app/models | head -12

echo
echo '=== W3. 文档/基线里有没有写死的 digest 值 ==='
grep -rn 'verification_digest' docs/*.json PROGRESS.md ACCEPTANCE_REPORT.md 2>/dev/null | head

echo
echo '=== W4. tests 是否断言具体 digest 值（若有则会变红） ==='
grep -rn --include='*.py' 'verification_digest ==' tests | head

echo
echo '=== W5. errors.py 是如何进入闭包的（从 cocotb_runner 传导） ==='
grep -n 'from app\.\|import app\.' app/tools/eda/cocotb_runner.py | head -20
