#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== P1. llm_transport 里 _SK_PATTERN 的用途（拦截还是仅脱敏日志） ==='
grep -n '_SK_PATTERN\|_BEARER_PATTERN\|_redact\|def ' app/agent/llm_transport.py | head -40

echo
echo '=== P2. llm_transport 脱敏函数上下文 ==='
sed -n '70,120p' app/agent/llm_transport.py

echo
echo '=== P3. LLM 到底生成什么语言（designers 的解析器） ==='
sed -n '60,160p' app/agent/designers.py

echo
echo '=== P4. 测试文件是模板还是有 LLM 生成 ==='
grep -rn --include='*.py' -E 'fifo_test|_test\.py|TESTBENCH|testbench_src' app/agent app/tools/eda app/runtime | grep -v 'import_guard' | head -20

echo
echo '=== P5. cocotb 测试文件来源：读取 or 写出 ==='
grep -rn --include='*.py' -E 'verification' app/tools/eda/cocotb_runner.py | head -15
