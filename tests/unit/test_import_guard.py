"""Phase 3.5 E1：生成代码的导入白名单（静态扫描，只降低风险）。

这些测试同时钉住一条诚实约束：扫描通过**不等于**安全，``message`` 必须写明这一点。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.import_guard import check_source, inspect_testbench

REPO_ROOT = Path(__file__).resolve().parents[2]
TESTBENCH = REPO_ROOT / "examples" / "fifo" / "verification" / "fifo_test.py"


def test_repo_testbench_passes_static_check():
    inspection = inspect_testbench(TESTBENCH.read_text(encoding="utf-8"))

    assert inspection.ok, inspection.message
    roots = {module.split(".", 1)[0] for module in inspection.modules}
    assert {"cocotb", "app"} <= roots


def test_ok_message_never_claims_a_security_guarantee():
    inspection = check_source("import cocotb\n")

    assert inspection.ok
    assert "不构成安全保证" in inspection.message


@pytest.mark.parametrize(
    "source",
    [
        "import subprocess\n",
        "import socket\n",
        "from urllib.request import urlopen\n",
        "import os, pickle\n",
        "import importlib\n",
    ],
)
def test_network_process_and_serialization_modules_are_rejected(source: str):
    inspection = check_source(source)

    assert not inspection.ok
    assert inspection.violations, "违规必须给出具体条目，不能只给一个 False"


def test_dynamic_execution_entrypoints_are_rejected():
    # 这些危险调用只是"被扫描的文本"：check_source 用 ast.parse 解析，绝不执行。
    inspection = check_source("eval('1+1')\nexec('x = 1')\n__import__('os')\n")

    assert not inspection.ok
    details = " ".join(item.detail for item in inspection.violations)
    for name in ("eval", "exec", "__import__"):
        assert name in details


def test_relative_import_is_rejected():
    inspection = check_source("from .helpers import prepare\n")

    assert not inspection.ok
    assert "相对导入" in inspection.violations[0].detail


def test_syntax_error_is_reported_as_violation_not_raised():
    inspection = check_source("def broken(:\n")

    assert not inspection.ok
    assert "无法解析" in inspection.violations[0].detail


def test_violation_carries_line_number_for_review():
    inspection = check_source("import cocotb\n\nimport subprocess\n")

    assert [item.line for item in inspection.violations] == [3]


def test_module_outside_allowlist_is_rejected():
    inspection = check_source("import numpy\n")

    assert not inspection.ok
    assert "不在导入白名单内" in inspection.violations[0].detail


def test_violation_string_is_human_readable():
    violation = check_source("import subprocess\n").violations[0]

    assert str(violation).startswith("第 1 行：")