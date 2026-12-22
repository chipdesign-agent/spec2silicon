#!/usr/bin/env bash
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
PY=/home/aw/.venvs/cda/bin/python

echo '=== 1. test_db_profiles.py ==='
$PY -m pytest tests/unit/test_db_profiles.py -q 2>&1 | tail -6

echo
echo '=== 2. 导入冒烟（含门面与迁移 CLI） ==='
PYTHONPATH=. $PY - <<'PYEOF'
import app.agent
import app.agent.prompts
import app.agent.prompt_guard
import app.persistence.migrate
import app.persistence.platform_db
from app.persistence.platform_db import PlatformDatabase
import inspect

sig = inspect.signature(PlatformDatabase.ensure_unified_schema)
print("ensure_unified_schema 参数:", list(sig.parameters))
assert "allow_test" not in sig.parameters, "空转的授权旋钮又回来了"
try:
    import app.agent.import_guard  # noqa: F401
    print("!! import_guard 仍可导入")
except ModuleNotFoundError:
    print("import_guard 已不可导入")
try:
    import app.agent.input_view  # noqa: F401
    print("!! input_view 仍可导入")
except ModuleNotFoundError:
    print("input_view 已不可导入")
print("app.agent.__all__ 里残留的死符号:",
      [n for n in ("LLMInputView", "SourceInspection", "check_source", "inspect_testbench",
                   "InputViewError") if n in app.agent.__all__])
print("imports ok")
PYEOF

echo
echo '=== 3. ruff ==='
/home/aw/.local/bin/uv tool run --offline ruff check app tests 2>&1 | tail -8

echo
echo '=== 4. 全仓是否还引用已删符号（py + md 白名单外） ==='
grep -rn --include='*.py' 'import_guard\|input_view\|LLMInputView\|SourceInspection\|inspect_testbench\|InputViewError' app tests scripts | grep -v 'scratch/' || echo '（无）'
