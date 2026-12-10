"""EDA 探测测试：用真实（伪造的）可执行文件验证版本门禁与 NOT_INSTALLED 语义。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.errors import ToolNotInstalledError, UnsupportedToolError
from app.models.enums import ToolStatus
from app.runtime.process import ProcessExecutor
from app.tools.eda.registry import default_adapters, probe_environment
from app.tools.eda.verilator import VerilatorAdapter


def test_verilator_below_cocotb_requirement_is_unsupported(fake_tool_factory, executor_with_path):
    bin_dir = fake_tool_factory("verilator", "Verilator 5.020 2024-01-01 rev v5.020")
    executor = executor_with_path(bin_dir)

    probe = VerilatorAdapter(executor).probe()

    assert probe.status is ToolStatus.UNSUPPORTED
    # 版本串保留工具自己的写法（不归一化成 5.20.0）
    assert probe.version == "5.020"
    assert probe.version_parts is not None and probe.version_parts.as_tuple() == (5, 20, 0)
    assert "5.36.0" in probe.detail and "5.020" in probe.detail


def test_verilator_meeting_requirement_is_ok(fake_tool_factory, executor_with_path):
    bin_dir = fake_tool_factory("verilator", "Verilator 5.050 2025-01-01 rev v5.050")
    executor = executor_with_path(bin_dir)

    probe = VerilatorAdapter(executor).probe()

    assert probe.status is ToolStatus.OK
    assert probe.usable is True
    # 红线：报告里写工具真实串 5.050，而不是 5.50.0
    assert probe.version == "5.050"
    assert probe.version_parts is not None and probe.version_parts.as_tuple() == (5, 50, 0)
    assert probe.executable is not None and probe.executable.endswith("verilator")


def test_verilator_boundary_version_is_accepted_and_kept_raw(
    fake_tool_factory, executor_with_path
):
    bin_dir = fake_tool_factory("verilator", "Verilator 5.036 2024-10-27 rev v5.036")

    probe = VerilatorAdapter(executor_with_path(bin_dir)).probe()

    assert probe.status is ToolStatus.OK, "5.036 正好等于下限，不能判 UNSUPPORTED"
    assert probe.version == "5.036"


def test_require_available_raises_not_installed_when_binary_missing(
    tmp_path: Path, executor_with_path
):
    """红线 2：PATH 里没有 verilator 时必须 NOT_INSTALLED（PATH 只含空目录，不继承宿主）。"""
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    executor = executor_with_path(empty_bin, isolated=True)
    adapter = VerilatorAdapter(executor)

    assert adapter.probe().status is ToolStatus.NOT_INSTALLED
    with pytest.raises(ToolNotInstalledError):
        adapter.require_available()


def test_require_available_raises_unsupported_for_old_version(
    fake_tool_factory, executor_with_path
):
    bin_dir = fake_tool_factory("verilator", "Verilator 4.228 2021-01-01")
    adapter = VerilatorAdapter(executor_with_path(bin_dir))

    with pytest.raises(UnsupportedToolError):
        adapter.require_available()


def test_probe_result_is_cached(tmp_path: Path, executor_with_path):
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    adapter = VerilatorAdapter(executor_with_path(empty_bin, isolated=True))
    first = adapter.probe()
    second = adapter.probe()
    refreshed = adapter.probe(refresh=True)

    assert first is second
    assert refreshed is not first


def test_environment_report_reflects_real_probe_of_this_host(tmp_path: Path):
    from app.runtime.process import PASSTHROUGH_ENV

    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    executor = ProcessExecutor(base_env=base_env, default_cwd=tmp_path)

    report = probe_environment(executor, adapters=default_adapters(executor), host="test-host")

    assert {probe.tool for probe in report.probes} == {
        "verilator",
        "make",
        "yosys",
        "sby",
        "openroad",
        "docker",
        # 商业综合器探测（只探测，不授予执行能力）
        "dc",
        "genus",
        "vivado",
    }
    for probe in report.probes:
        assert isinstance(probe.status, ToolStatus)
        # 红线 2：没有真实可执行文件时不得出现 OK
        if probe.status is ToolStatus.NOT_INSTALLED:
            assert probe.version is None
    table = report.markdown_table()
    assert table.startswith("| 工具 | 状态 | 版本 | 可执行文件 |")
    assert sum(1 for line in table.splitlines() if line.startswith("| ")) == len(report.probes) + 1
