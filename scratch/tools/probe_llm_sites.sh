#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== L1. 提示词构造点（真正喂给模型的地方） ==='
grep -rn --include='*.py' -E 'HumanMessage|SystemMessage|\.invoke\(|chat\.|llm\.|prompt' app/agent | grep -v test | head -30

echo
echo '=== L2. app/agent 目录结构 ==='
find app/agent -name '*.py' | sort | head -40

echo
echo '=== L3. RTL / testbench 源码进入 LLM 上下文的地方（红线1/4 相关） ==='
grep -rn --include='*.py' -E 'rtl_content|rtl_text|source_code|read_text|\.sv\b|systemverilog' app/agent | head -25

echo
echo '=== L4. import_guard 的公开 API ==='
grep -nE '^(class|def) ' app/agent/import_guard.py

echo
echo '=== L5. import_guard 的 ALLOW 白名单与拒绝逻辑 ==='
sed -n '1,45p' app/agent/import_guard.py
