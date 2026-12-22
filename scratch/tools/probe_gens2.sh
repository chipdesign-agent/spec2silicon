#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== N1. 谁把 Python 源码写盘（testbench 落盘点） ==='
grep -rn --include='*.py' -E 'write_text|\.write\(|open\([^)]*["'\'']w' app/agent app/runtime app/tools/eda | grep -iv 'xml\|log\|json\|md\|csv\|report' | head -25

echo
echo '=== N2. testbench 生成的节点与产物字段 ==='
grep -rn --include='*.py' -E 'testbench|tb_source|_test\.py|verification_dir' app/agent | grep -v test_ | head -25

echo
echo '=== N3. 现役是否已有对生成代码的语法/安全校验 ==='
grep -rn --include='*.py' -E 'ast\.parse|compile\(|py_compile|check_source|syntax' app/agent app/tools/eda app/runtime | head -20

echo
echo '=== N4. LLM 返回值进出结构（generate 的调用与后续处理） ==='
grep -rn --include='*.py' -E '_llm\.generate|\.generate\(' app/agent | head -20

echo
echo '=== N5. prompt_guard 是否含密钥检出 ==='
grep -rn -iE 'secret|apikey|api_key|token|akia|bearer' app/agent/prompt_guard.py | head
