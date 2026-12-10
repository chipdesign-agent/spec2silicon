"""综合适配器核心模型测试：SynthesisTarget / SynthesisRequest / SynthesisReport / SynthesisProfile。

红线验证：
- signoff 恒为 False
- simulation_pass 恒为 False
- 工具缺失 → NOT_INSTALLED
- 许可缺失 → LICENSE_UNAVAILABLE
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.tools.eda.synthesis import (
    SynthesisAdapter,
    SynthesisReport,
    SynthesisTarget,
)
from app.tools.eda.synthesis_profiles import (
    BUILTIN_SYNTHESIS_PROFILES,
    find_synthesis_profile,
    list_profiles_by_target,
    list_synthesis_profiles,
)


class TestSynthesisTarget:
    def test_enum_values(self):
        assert SynthesisTarget.ASIC == "asic"
        assert SynthesisTarget.FPGA == "fpga"

    def test_enum_members(self):
        assert set(SynthesisTarget) == {SynthesisTarget.ASIC, SynthesisTarget.FPGA}


class TestSynthesisReport:
    def test_signoff_always_false(self):
        """红线：signoff 恒为 False，平台不提供签核结论。"""
        report = SynthesisReport(
            status="OK",
            run_id="run-1",
            top="fifo",
            tool="yosys",
            target=SynthesisTarget.ASIC,
            isolation="none",
        )
        assert report.signoff is False

    def test_simulation_pass_always_false(self):
        """红线：综合报告不包含仿真结论。"""
        report = SynthesisReport(
            status="OK",
            run_id="run-1",
            top="fifo",
            tool="yosys",
            target=SynthesisTarget.ASIC,
            isolation="none",
        )
        assert report.simulation_pass is False

    def test_frozen_model(self):
        """报告不可变。"""
        report = SynthesisReport(
            status="OK",
            run_id="run-1",
            top="fifo",
            tool="yosys",
            target=SynthesisTarget.ASIC,
            isolation="none",
        )
        with pytest.raises(ValidationError):
            report.status = "ERROR"  # type: ignore[misc]

    def test_fpga_fields(self):
        """FPGA 报告可以携带器件资源使用率。"""
        report = SynthesisReport(
            status="OK",
            run_id="run-1",
            top="fifo",
            tool="yosys",
            target=SynthesisTarget.FPGA,
            isolation="none",
            part_number="xc7a35t",
            lut_usage=0.15,
            ff_usage=0.05,
            bram_usage=0.0,
        )
        assert report.part_number == "xc7a35t"
        assert report.lut_usage == 0.15
        assert report.ff_usage == 0.05
        assert report.bram_usage == 0.0

    def test_asic_fields(self):
        """ASIC 报告可以携带 cell 计数和面积。"""
        report = SynthesisReport(
            status="OK",
            run_id="run-1",
            top="fifo",
            tool="yosys",
            target=SynthesisTarget.ASIC,
            isolation="docker",
            cells=42,
            cell_types={"BUF": 10, "INV": 5, "DFF": 27},
            area=1234.5,
            area_unit="liberty_area_unit",
        )
        assert report.cells == 42
        assert report.cell_types == {"BUF": 10, "INV": 5, "DFF": 27}
        assert report.area == 1234.5

    def test_not_installed_status(self):
        """工具缺失时 status 为 NOT_INSTALLED。"""
        report = SynthesisReport(
            status="NOT_INSTALLED",
            run_id="run-1",
            top="fifo",
            tool="dc",
            target=SynthesisTarget.ASIC,
            isolation="none",
            reason="Design Compiler not found in PATH",
        )
        assert report.status == "NOT_INSTALLED"
        assert report.cells is None
        assert report.area is None


class TestSynthesisProfile:
    def test_builtin_profiles_count(self):
        """至少 5 个内置 Profile：yosys-asic, yosys-fpga, dc-asic, genus-asic, vivado-fpga。"""
        assert len(BUILTIN_SYNTHESIS_PROFILES) >= 5

    def test_profile_ids_unique(self):
        """Profile ID 不重复。"""
        ids = [p.profile_id for p in BUILTIN_SYNTHESIS_PROFILES]
        assert len(ids) == len(set(ids))

    def test_yosys_is_local_runnable(self):
        """Yosys 是唯一允许本地执行的综合工具。"""
        for profile in BUILTIN_SYNTHESIS_PROFILES:
            if profile.tool == "yosys":
                assert profile.local_runnable is True
                assert profile.experimental is False
            else:
                assert profile.local_runnable is False
                assert profile.experimental is True

    def test_find_profile(self):
        profile = find_synthesis_profile("yosys-asic")
        assert profile.tool == "yosys"
        assert profile.target == SynthesisTarget.ASIC

    def test_find_unknown_profile_raises(self):
        with pytest.raises(KeyError, match="未知的综合 Profile"):
            find_synthesis_profile("nonexistent-tool")

    def test_list_by_target_asic(self):
        asic_profiles = list_profiles_by_target(SynthesisTarget.ASIC)
        assert len(asic_profiles) >= 3  # yosys-asic, dc-asic, genus-asic
        assert all(p.target == SynthesisTarget.ASIC for p in asic_profiles)

    def test_list_by_target_fpga(self):
        fpga_profiles = list_profiles_by_target(SynthesisTarget.FPGA)
        assert len(fpga_profiles) >= 2  # yosys-fpga, vivado-fpga
        assert all(p.target == SynthesisTarget.FPGA for p in fpga_profiles)

    def test_list_all_profiles(self):
        all_profiles = list_synthesis_profiles()
        assert all_profiles == BUILTIN_SYNTHESIS_PROFILES


class TestSynthesisAdapterProtocol:
    def test_protocol_is_runtime_checkable(self):
        """SynthesisAdapter 是 runtime_checkable Protocol。"""

        class FakeAdapter:
            tool = "fake"
            target = SynthesisTarget.ASIC

            def probe(self, *, refresh: bool = False):
                return None

            def describe(self) -> str:
                return "fake adapter"

            def synthesize(self, request, *, store, executor):
                return None

        assert isinstance(FakeAdapter(), SynthesisAdapter)
