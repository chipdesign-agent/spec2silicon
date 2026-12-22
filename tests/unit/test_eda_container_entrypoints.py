"""容器入口必须在缺少宿主数据库驱动的环境里也能导入。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from app.models.execution import ExecutionResult
from app.tools.eda.job_simulation import _print_simulation_output

ROOT = Path(__file__).resolve().parents[2]

_PROBE = """
import importlib.abc
import sys

BLOCKED = {"pymysql", "minio"}


class Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in BLOCKED:
            raise ImportError(f"container image has no {name}")
        return None


sys.meta_path.insert(0, Blocker())
import app.tools.eda.job_advanced  # noqa: F401
import app.tools.eda.job_lint  # noqa: F401
import app.tools.eda.job_simulation  # noqa: F401
print("ok")
"""


def test_container_job_entries_import_without_database_drivers():
    result = subprocess.run(
        [sys.executable, "-c", _PROBE], cwd=ROOT, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_failed_simulation_output_retains_error_and_redacts_locations(capsys: pytest.CaptureFixture[str]) -> None:
    _print_simulation_output(ExecutionResult(
        command_key="make.bundle_sim",
        argv=("make",),
        exit_code=2,
        stdout="start\n" + "x" * 10_000 + "\nend",
        stderr="%Error: failed to elaborate /workspace/design/top.sv",
        duration_s=2.0,
    ))
    captured = capsys.readouterr().err
    assert "make.bundle_sim · exit 2" in captured
    assert "%Error: failed to elaborate <path>" in captured
    assert "output excerpt" in captured
    assert "start\n" in captured and "\nend" in captured
    assert "/workspace" not in captured
    assert len(captured) < 7000
