#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== S1. v2/prompts 是否复用 RenderedPrompt ==='
grep -n 'RenderedPrompt\|import' app/agent/v2/prompts.py | head -20
echo '--- v2 里构造 prompt 的函数 ---'
grep -nE '^def ' app/agent/v2/prompts.py

echo
echo '=== S2. RenderedPrompt 被谁构造（是否唯一收口） ==='
grep -rn --include='*.py' 'RenderedPrompt(' app | head -20

echo
echo '=== S3. 现有测试对 InputViewError / assert_no_secrets 的断言 ==='
grep -rn --include='*.py' 'InputViewError\|assert_no_secrets\|LLMInputView\|input_view' tests scripts | head -20

echo
echo '=== S4. import_guard 的测试 ==='
grep -rn --include='*.py' 'import_guard\|check_source\|inspect_testbench' tests scripts | head -20

echo
echo '=== S5. 是否有 except ValueError 依赖 InputViewError 基类 ==='
grep -rn --include='*.py' -B2 -A2 'InputViewError' app tests | grep -n 'except' | head
