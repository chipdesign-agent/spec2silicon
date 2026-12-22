#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== I1. 安全护栏符号的调用点（排除定义处与 __init__ 再导出） ==='
for c in check_source inspect_testbench assert_no_secrets LLMInputView SourceInspection InputViewError; do
  echo "--- $c ---"
  grep -rn --include='*.py' "\b$c\b" app scripts | grep -vE 'app/agent/(__init__|import_guard|input_view)\.py' | head -6
done

echo
echo '=== I2. sandbox.recovery 的 SandboxRecovery 是否有调用点 ==='
grep -rn --include='*.py' '\bSandboxRecovery\b' app scripts | grep -v 'sandbox/recovery.py' | head -8

echo
echo '=== I3. 这些导出符号有没有进 __all__（=对外承诺 API） ==='
grep -n 'SandboxRecovery\|check_source\|assert_no_secrets' app/sandbox/__init__.py app/agent/__init__.py | head -12

echo
echo '=== I4. tests 侧对护栏的覆盖（说明它"本该"生效） ==='
grep -rln --include='*.py' 'check_source\|assert_no_secrets\|SandboxRecovery' tests | head -8
