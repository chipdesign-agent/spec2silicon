#!/usr/bin/env bash
# 删除护栏前的四项核查（用户明确要求）：
#   1 动态导入 / 字符串化引用
#   2 外部 API / 插件 / 控制台入口引用
#   3 其他模块是否依赖其类型定义
#   4 测试里的独立契约断言归属
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1

echo '=== 1a. 动态导入机制（importlib / __import__ / 属性取名） ==='
grep -rn -E 'importlib|__import__|getattr\((app|mod|pkg)' --include='*.py' app scripts tests | head -20

echo
echo '=== 1b. 符号被字符串化引用（配置、注册表、插件名单） ==='
grep -rn -E "['\"](check_source|inspect_testbench|SourceInspection|LLMInputView|import_guard)" --include='*.py' --include='*.yaml' --include='*.yml' --include='*.json' --include='*.toml' app scripts tests config web 2>/dev/null | head -20

echo
echo '=== 2a. pyproject 控制台入口（唯一入口是否间接命中） ==='
grep -n -A4 '\[project.scripts\]' pyproject.toml

echo
echo '=== 2b. API 层是否暴露（v1/v2/v3 路由） ==='
grep -rn -E 'import_guard|LLMInputView|check_source|inspect_testbench' --include='*.py' app/api | head -10
echo '--- (空 = API 不暴露) ---'

echo
echo '=== 3a. 谁 import 这两个模块/符号（排除定义文件本身） ==='
grep -rn -E 'from app\.agent\.import_guard|from app\.agent\.input_view|import_guard|LLMInputView|SourceInspection|inspect_testbench' --include='*.py' app tests scripts | grep -v -E '^app/agent/(import_guard|input_view)\.py:' | head -20

echo
echo '=== 3b. app.agent 门面导入（__init__ re-export 的实际消费者） ==='
grep -rn -E 'from app\.agent import [^_]|from app\.agent import$' --include='*.py' app tests scripts | head -20

echo
echo '=== 4. 测试文件规模与归属 ==='
wc -l tests/unit/test_import_guard.py tests/unit/test_input_view.py

echo
echo '=== 4b. test_input_view.py 里哪些用例只测 LLMInputView，哪些测活护栏 ==='
grep -n -E '^def test_|^async def test_|LLMInputView|assert_no_secrets|RenderedPrompt' tests/unit/test_input_view.py
