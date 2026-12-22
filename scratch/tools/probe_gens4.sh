#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== Q1. redact 的所有调用点（出向 or 入向） ==='
grep -rn --include='*.py' 'redact' app | head -20

echo
echo '=== Q2. generate 发请求前是否对 prompt 做任何处理 ==='
sed -n '217,266p' app/agent/llm_transport.py

echo
echo '=== Q3. 全仓出向密钥拦截（除 input_view 外是否还有） ==='
grep -rn --include='*.py' -E 'assert_no_secrets|no_secrets|secret_scan|_leak|AKIA' app scripts | head -20

echo
echo '=== Q4. LLM 是否生成过 Python 源码（debug 链路产出物类型） ==='
sed -n '400,435p' app/agent/debug_policy.py

echo
echo '=== Q5. patches.py 应用的补丁语言与落盘 ==='
grep -n -E 'def |\.sv|python|\.py' app/agent/patches.py | head -30
