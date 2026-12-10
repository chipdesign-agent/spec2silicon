"""FPGA / ASIC 实现流模型单元测试。

覆盖：
- FPGATargetConfig 验证
- FPGAImplementationRequest 验证
- FPGAResourceUtilization 计算
- FPGAImplementationReport signoff 恒为 False
- ASICTargetConfig 验证
- ASICImplementationRequest 验证
- ASICPPAMetrics 验证
- ASICImplementationReport signoff 恒为 False
- ArtifactKind 扩展
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.tools.eda.asic_impl import (
    ASICImplementationReport,
    ASICImplementationRequest,
    ASICPPAMetrics,
    ASICTargetConfig,
)
from app.tools.eda.fpga_impl import (
    FPGAFamily,
    FPGAImplementationReport,
    FPGAImplementationRequest,
    FPGAResourceUtilization,
    FPGATargetConfig,
    FPGATimingResult,
    FPGAVendor,
)


def _ref(name: str = "test") -> ArtifactRef:
    return ArtifactRef(
        run_id="run1", name=name, version=1, filename=f"{name}.v",
        checksum="sha256:" + "a" * 64, size_bytes=100,
        media_type="application/octet-stream", kind=ArtifactKind.RTL,
    )


# ---------------------------------------------------------------------------
# FPGA 模型
# ---------------------------------------------------------------------------


class TestFPGATargetConfig:
    def test_minimal_config(self) -> None:
        cfg = FPGATargetConfig(vendor=FPGAVendor.XILINX, part_number="xc7a35t")
        assert cfg.vendor == FPGAVendor.XILINX
        assert cfg.part_number == "xc7a35t"
        assert cfg.family is None

    def test_full_config(self) -> None:
        cfg = FPGATargetConfig(
            vendor=FPGAVendor.INTEL,
            family=FPGAFamily.CYCLONE_V,
            part_number="5CEBA2F23C8",
            pin_constraints=_ref("pins"),
            timing_constraints=_ref("timing"),
            target_frequency_mhz=100.0,
        )
        assert cfg.family == FPGAFamily.CYCLONE_V
        assert cfg.target_frequency_mhz == 100.0

    def test_frozen(self) -> None:
        cfg = FPGATargetConfig(vendor=FPGAVendor.XILINX, part_number="xc7a35t")
        with pytest.raises(ValidationError):
            cfg.part_number = "changed"  # type: ignore[misc]

    def test_frequency_bounds(self) -> None:
        with pytest.raises(ValidationError):
            FPGATargetConfig(
                vendor=FPGAVendor.XILINX, part_number="xc7a35t",
                target_frequency_mhz=0,
            )
        with pytest.raises(ValidationError):
            FPGATargetConfig(
                vendor=FPGAVendor.XILINX, part_number="xc7a35t",
                target_frequency_mhz=20000,
            )


class TestFPGAImplementationRequest:
    def test_minimal_request(self) -> None:
        req = FPGAImplementationRequest(
            run_id="r1", design_id="d1", revision_id="rev1",
            target=FPGATargetConfig(vendor=FPGAVendor.XILINX, part_number="xc7a35t"),
            flow_id="fpga-opensource",
            top_module="fifo",
        )
        assert req.flow_id == "fpga-opensource"

    def test_invalid_flow_id(self) -> None:
        with pytest.raises(ValidationError):
            FPGAImplementationRequest(
                run_id="r1", design_id="d1", revision_id="rev1",
                target=FPGATargetConfig(vendor=FPGAVendor.XILINX, part_number="xc7a35t"),
                flow_id="INVALID!",
                top_module="fifo",
            )


class TestFPGAResourceUtilization:
    def test_lut_fraction(self) -> None:
        util = FPGAResourceUtilization(lut_total=1000, lut_used=250)
        assert util.lut_fraction == 0.25

    def test_lut_fraction_none_when_missing(self) -> None:
        util = FPGAResourceUtilization()
        assert util.lut_fraction is None

    def test_lut_fraction_none_when_zero_total(self) -> None:
        util = FPGAResourceUtilization(lut_total=0, lut_used=0)
        assert util.lut_fraction is None


class TestFPGATimingResult:
    def test_timing_met(self) -> None:
        timing = FPGATimingResult(
            met=True, wns_ns=0.5, tns_ns=0.0,
            clock_period_ns=10.0, max_frequency_mhz=105.0,
        )
        assert timing.met is True

    def test_timing_not_met(self) -> None:
        timing = FPGATimingResult(met=False, wns_ns=-0.3)
        assert timing.met is False
        assert timing.wns_ns == -0.3


class TestFPGAImplementationReport:
    def test_signoff_always_false(self) -> None:
        report = FPGAImplementationReport(
            status="OK", run_id="r1", design_id="d1", revision_id="rev1",
            flow_id="fpga-opensource", tool="vivado", part_number="xc7a35t",
            isolation="none",
        )
        assert report.signoff is False
        assert report.simulation_pass is False

    def test_frozen(self) -> None:
        report = FPGAImplementationReport(
            status="OK", run_id="r1", design_id="d1", revision_id="rev1",
            flow_id="fpga-opensource", tool="vivado", part_number="xc7a35t",
            isolation="none",
        )
        with pytest.raises(ValidationError):
            report.status = "ERROR"  # type: ignore[misc]

    def test_with_utilization(self) -> None:
        util = FPGAResourceUtilization(lut_total=2000, lut_used=500)
        report = FPGAImplementationReport(
            status="OK", run_id="r1", design_id="d1", revision_id="rev1",
            flow_id="fpga-opensource", tool="yosys+nextpnr", part_number="xc7a35t",
            isolation="none", utilization=util,
        )
        assert report.utilization.lut_fraction == 0.25


# ---------------------------------------------------------------------------
# ASIC 模型
# ---------------------------------------------------------------------------


class TestASICTargetConfig:
    def test_minimal_config(self) -> None:
        cfg = ASICTargetConfig(
            process_node="sky130", pdk_name="sky130fdl",
            liberty=_ref("lib"), tech_lef=_ref("tech"),
            cell_lefs=(_ref("cell"),),
        )
        assert cfg.process_node == "sky130"
        assert cfg.utilization_pct == 30.0

    def test_full_config(self) -> None:
        cfg = ASICTargetConfig(
            process_node="sky130", pdk_name="sky130fdl",
            liberty=_ref("lib"), tech_lef=_ref("tech"),
            cell_lefs=(_ref("cell1"), _ref("cell2")),
            sdc=_ref("sdc"),
            utilization_pct=45.0, clock_period_ns=5.0,
            clock_port="sys_clk", operating_corner="ss",
        )
        assert cfg.clock_period_ns == 5.0
        assert cfg.operating_corner == "ss"

    def test_utilization_bounds(self) -> None:
        with pytest.raises(ValidationError):
            ASICTargetConfig(
                process_node="sky130", pdk_name="sky130",
                liberty=_ref("lib"), tech_lef=_ref("tech"),
                cell_lefs=(_ref("cell"),),
                utilization_pct=0.5,
            )

    def test_clock_port_pattern(self) -> None:
        with pytest.raises(ValidationError):
            ASICTargetConfig(
                process_node="sky130", pdk_name="sky130",
                liberty=_ref("lib"), tech_lef=_ref("tech"),
                cell_lefs=(_ref("cell"),),
                clock_port="123invalid",
            )


class TestASICImplementationRequest:
    def test_minimal_request(self) -> None:
        req = ASICImplementationRequest(
            run_id="r1", design_id="d1", revision_id="rev1",
            target=ASICTargetConfig(
                process_node="sky130", pdk_name="sky130",
                liberty=_ref("lib"), tech_lef=_ref("tech"),
                cell_lefs=(_ref("cell"),),
            ),
            flow_id="asic-opensource",
            top_module="fifo",
        )
        assert req.flow_id == "asic-opensource"


class TestASICPPAMetrics:
    def test_all_none_by_default(self) -> None:
        ppa = ASICPPAMetrics()
        assert ppa.area_um2 is None
        assert ppa.wns_ns is None
        assert ppa.total_power_mw is None

    def test_valid_metrics(self) -> None:
        ppa = ASICPPAMetrics(
            area_um2=1500.0, wns_ns=0.5, frequency_mhz=200.0,
            total_power_mw=10.0, total_cells=500,
        )
        assert ppa.area_um2 == 1500.0
        assert ppa.frequency_mhz == 200.0

    def test_negative_area_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ASICPPAMetrics(area_um2=-1.0)


class TestASICImplementationReport:
    def test_signoff_always_false(self) -> None:
        report = ASICImplementationReport(
            status="OK", run_id="r1", design_id="d1", revision_id="rev1",
            flow_id="asic-opensource", tool="openroad",
            process_node="sky130", pdk_name="sky130",
            isolation="docker",
        )
        assert report.signoff is False
        assert report.simulation_pass is False

    def test_with_ppa(self) -> None:
        ppa = ASICPPAMetrics(area_um2=2000.0, wns_ns=0.3, total_cells=1000)
        report = ASICImplementationReport(
            status="OK", run_id="r1", design_id="d1", revision_id="rev1",
            flow_id="asic-opensource", tool="openroad",
            process_node="sky130", pdk_name="sky130",
            isolation="docker", ppa=ppa,
        )
        assert report.ppa.area_um2 == 2000.0
        assert report.timing_scope == "single_corner_global_route_estimate"


# ---------------------------------------------------------------------------
# ArtifactKind 扩展
# ---------------------------------------------------------------------------


class TestArtifactKindExtension:
    def test_new_kinds_exist(self) -> None:
        assert ArtifactKind.NETLIST == "NETLIST"
        assert ArtifactKind.TIMING == "TIMING"
        assert ArtifactKind.PLACEMENT == "PLACEMENT"
        assert ArtifactKind.ROUTING == "ROUTING"
        assert ArtifactKind.BITSTREAM == "BITSTREAM"
        assert ArtifactKind.GDS == "GDS"
        assert ArtifactKind.DEF == "DEF"
        assert ArtifactKind.SPEF == "SPEF"
        assert ArtifactKind.DRC == "DRC"
        assert ArtifactKind.LVS == "LVS"
        assert ArtifactKind.PPA == "PPA"

    def test_existing_kinds_preserved(self) -> None:
        assert ArtifactKind.RTL == "RTL"
        assert ArtifactKind.BACKEND == "BACKEND"
        assert ArtifactKind.REPORT == "REPORT"
        assert ArtifactKind.FORMAL == "FORMAL"
