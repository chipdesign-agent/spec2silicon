"""ToolAdapter 层单元测试。

覆盖：
- YosysToolAdapter：prepare_inputs（FPGA/ASIC）、parse_metrics、classify_artifacts
- OpenROADToolAdapter：prepare_inputs、parse_metrics、classify_artifacts
- ToolAdapter Protocol 验证
- 注册表操作
"""
from __future__ import annotations

from pathlib import Path

from app.models.enums import ArtifactKind
from app.tools.eda.tool_adapter import (
    OpenROADToolAdapter,
    ParsedMetrics,
    ToolAdapter,
    ToolInput,
    YosysToolAdapter,
    get_tool_adapter,
    register_tool_adapter,
)

# ---------------------------------------------------------------------------
# YosysToolAdapter
# ---------------------------------------------------------------------------


class TestYosysToolAdapter:
    def setup_method(self) -> None:
        self.adapter = YosysToolAdapter()

    def test_tool_name(self) -> None:
        assert self.adapter.tool_name == "yosys"

    def test_prepare_fpga_inputs(self) -> None:
        result = self.adapter.prepare_inputs(
            top_module="fifo", sources=["source_0.sv"],
            workspace_path=Path("/tmp"), part_number="xc7a35t", is_fpga=True,
        )
        assert isinstance(result, ToolInput)
        assert "synth_fpga.ys" in result.files
        script = result.files["synth_fpga.ys"].decode()
        assert "synth_xilinx" in script
        assert "fifo" in script
        assert result.command_key == "yosys.synth"

    def test_prepare_fpga_ice40(self) -> None:
        result = self.adapter.prepare_inputs(
            top_module="blink", sources=["source_0.sv"],
            workspace_path=Path("/tmp"), part_number="ice40hx1k", is_fpga=True,
        )
        script = result.files["synth_fpga.ys"].decode()
        assert "synth_ice40" in script

    def test_prepare_asic_inputs(self) -> None:
        result = self.adapter.prepare_inputs(
            top_module="fifo", sources=["source_0.sv"],
            workspace_path=Path("/tmp"), liberty=b"library(cells) {}",
        )
        assert "synth.ys" in result.files
        assert "cells.lib" in result.files
        script = result.files["synth.ys"].decode()
        assert "read_liberty" in script
        assert "synth -top fifo" in script

    def test_prepare_asic_no_liberty(self) -> None:
        result = self.adapter.prepare_inputs(
            top_module="fifo", sources=["source_0.sv"],
            workspace_path=Path("/tmp"),
        )
        assert "cells.lib" not in result.files
        script = result.files["synth.ys"].decode()
        assert "read_liberty" not in script

    def test_parse_metrics_from_stat(self) -> None:
        stat = b"""
=== design ===
Number of wires:             42
Number of cells:            128
Chip area for module 'fifo': 1523.45
"""
        metrics = self.adapter.parse_metrics(
            {"stat.rpt": stat}, top_module="fifo",
        )
        assert metrics.cells == 128
        assert metrics.area_um2 == 1523.45

    def test_parse_metrics_from_log(self) -> None:
        log = b"""
Number of LUTs: 45
Number of FFs: 12
"""
        metrics = self.adapter.parse_metrics(
            {"yosys.log": log}, top_module="fifo",
        )
        assert metrics.lut_used == 45
        assert metrics.ff_used == 12

    def test_parse_metrics_empty(self) -> None:
        metrics = self.adapter.parse_metrics({}, top_module="fifo")
        assert metrics.cells is None
        assert metrics.area_um2 is None

    def test_classify_artifacts(self) -> None:
        files = {
            "netlist.v": b"module fifo; endmodule",
            "stat.rpt": b"Number of cells: 10",
            "yosys.log": b"done",
        }
        classifications = self.adapter.classify_artifacts(files)
        assert len(classifications) == 3
        kinds = {c.filename: c.kind for c in classifications}
        assert kinds["netlist.v"] == ArtifactKind.NETLIST
        assert kinds["stat.rpt"] == ArtifactKind.REPORT

    def test_detect_fpga_family(self) -> None:
        assert YosysToolAdapter._detect_fpga_family("xc7a35t") == "xc7"
        assert YosysToolAdapter._detect_fpga_family("xcu001") == "xcu"
        assert YosysToolAdapter._detect_fpga_family("ice40hx1k") == "ice40"
        assert YosysToolAdapter._detect_fpga_family("ecp5-25f") == "ecp5"
        assert YosysToolAdapter._detect_fpga_family("foobar") == "generic"
        assert YosysToolAdapter._detect_fpga_family(None) == "generic"


# ---------------------------------------------------------------------------
# OpenROADToolAdapter
# ---------------------------------------------------------------------------


class TestOpenROADToolAdapter:
    def setup_method(self) -> None:
        self.adapter = OpenROADToolAdapter()

    def test_tool_name(self) -> None:
        assert self.adapter.tool_name == "openroad"

    def test_prepare_inputs(self) -> None:
        result = self.adapter.prepare_inputs(
            top_module="fifo", sources=["netlist.v"],
            workspace_path=Path("/tmp"),
            pdk_files={"sky130.lef": b"LEF", "cells.lib": b"LIB"},
            utilization=40.0, clock_period_ns=5.0,
        )
        assert "config.tcl" in result.files
        config = result.files["config.tcl"].decode()
        assert "set TOP fifo" in config
        assert "set UTILIZATION 40.0" in config
        assert "set CLOCK_PERIOD 5.0" in config
        assert "sky130.lef" in config

    def test_parse_area_metrics(self) -> None:
        area_rpt = b"Design area 2500.5 um^2"
        metrics = self.adapter.parse_metrics(
            {"report_area.rpt": area_rpt}, top_module="fifo",
        )
        assert metrics.area_um2 == 2500.5

    def test_parse_timing_metrics(self) -> None:
        timing_rpt = b"worst slack -0.125"
        metrics = self.adapter.parse_metrics(
            {"report_timing.rpt": timing_rpt}, top_module="fifo",
        )
        assert metrics.wns_ns == -0.125

    def test_parse_drc_metrics(self) -> None:
        drc_rpt = b"number of violations = 3"
        metrics = self.adapter.parse_metrics(
            {"report_drc.rpt": drc_rpt}, top_module="fifo",
        )
        assert metrics.drc_violations == 3

    def test_classify_artifacts(self) -> None:
        files = {
            "design.def": b"DEF",
            "design.gds": b"GDS",
            "report_timing.rpt": b"timing",
            "report_drc.rpt": b"drc",
            "route.odb": b"ODB",
        }
        classifications = self.adapter.classify_artifacts(files)
        kinds = {c.filename: c.kind for c in classifications}
        assert kinds["design.def"] == ArtifactKind.DEF
        assert kinds["design.gds"] == ArtifactKind.GDS
        assert kinds["report_timing.rpt"] == ArtifactKind.TIMING
        assert kinds["report_drc.rpt"] == ArtifactKind.DRC
        assert kinds["route.odb"] == ArtifactKind.PLACEMENT


# ---------------------------------------------------------------------------
# Protocol + Registry
# ---------------------------------------------------------------------------


class TestToolAdapterProtocol:
    def test_yosys_is_adapter(self) -> None:
        adapter = YosysToolAdapter()
        assert isinstance(adapter, ToolAdapter)

    def test_openroad_is_adapter(self) -> None:
        adapter = OpenROADToolAdapter()
        assert isinstance(adapter, ToolAdapter)


class TestToolAdapterRegistry:
    def test_get_yosys(self) -> None:
        adapter = get_tool_adapter("yosys")
        assert adapter is not None
        assert adapter.tool_name == "yosys"

    def test_get_openroad(self) -> None:
        adapter = get_tool_adapter("openroad")
        assert adapter is not None

    def test_get_unknown(self) -> None:
        assert get_tool_adapter("nonexistent") is None

    def test_register_custom(self) -> None:
        class CustomAdapter:
            tool_name = "custom"
            def prepare_inputs(self, **kw): return ToolInput()
            def parse_metrics(self, **kw): return ParsedMetrics()
            def classify_artifacts(self, files): return []

        register_tool_adapter("custom", CustomAdapter())
        assert get_tool_adapter("custom") is not None
        assert get_tool_adapter("custom").tool_name == "custom"
