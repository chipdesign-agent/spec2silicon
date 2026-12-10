"""ToolAdapter 层：工具参数转换与报告解析。

每个 EDA 工具有一个 ToolAdapter，负责：
- prepare_inputs(): 将通用请求转换为工具特定的输入（脚本、配置文件）
- parse_outputs(): 将工具输出解析为结构化报告
- identify_artifacts(): 识别和分类产物文件

Runner 只编排阶段，不关心工具细节。
ToolAdapter 只处理单个工具的输入输出，不关心阶段依赖。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import ArtifactKind
from app.observability.logging import get_logger

logger = get_logger("tools.eda.tool_adapter")


# ---------------------------------------------------------------------------
# 通用模型
# ---------------------------------------------------------------------------


class ToolInput(BaseModel):
    """ToolAdapter 产生的工具输入。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    files: dict[str, bytes] = Field(default_factory=dict)
    command_key: str = ""
    argv_positionals: tuple[str, ...] = ()
    timeout_s: float = 600.0


class ParsedMetrics(BaseModel):
    """从工具报告中解析出的指标。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    cells: int | None = None
    area_um2: float | None = None
    frequency_mhz: float | None = None
    wns_ns: float | None = None
    tns_ns: float | None = None
    lut_used: int | None = None
    lut_total: int | None = None
    ff_used: int | None = None
    ff_total: int | None = None
    bram_used: int | None = None
    bram_total: int | None = None
    power_mw: float | None = None
    wirelength_um: float | None = None
    drc_violations: int | None = None
    extra: dict[str, float | int | str] = Field(default_factory=dict)


class ArtifactClassification(BaseModel):
    """产物文件分类结果。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    filename: str
    kind: ArtifactKind
    description: str = ""


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class ToolAdapter(Protocol):
    """工具适配器协议：参数转换 + 报告解析 + 产物识别。"""

    tool_name: str

    def prepare_inputs(
        self,
        *,
        top_module: str,
        sources: list[str],
        workspace_path: Path,
        constraints: dict[str, bytes] | None = None,
        **kwargs: object,
    ) -> ToolInput:
        """将通用请求转换为工具特定的输入文件。"""
        ...

    def parse_metrics(
        self,
        files: dict[str, bytes],
        *,
        top_module: str,
    ) -> ParsedMetrics:
        """从工具输出文件中解析指标。"""
        ...

    def classify_artifacts(
        self,
        files: dict[str, bytes],
    ) -> list[ArtifactClassification]:
        """识别和分类产物文件。"""
        ...


# ---------------------------------------------------------------------------
# Yosys ToolAdapter
# ---------------------------------------------------------------------------


class YosysToolAdapter:
    """Yosys 综合工具适配器。"""

    tool_name = "yosys"

    _FPGA_FAMILIES: dict[str, str] = {
        "xc7": "synth_xilinx -top {top} -edif {top}.edif",
        "xcu": "synth_xilinx -top {top} -edif {top}.edif",
        "ice40": "synth_ice40 -top {top} -blif {top}.blif",
        "ecp5": "synth_ecp5 -top {top} -json {top}.json",
        "generic": "synth -top {top}",
    }

    def prepare_inputs(
        self,
        *,
        top_module: str,
        sources: list[str],
        workspace_path: Path,
        constraints: dict[str, bytes] | None = None,
        liberty: bytes | None = None,
        part_number: str | None = None,
        is_fpga: bool = False,
        **kwargs: object,
    ) -> ToolInput:
        if is_fpga:
            return self._prepare_fpga(top_module, sources, part_number)
        return self._prepare_asic(top_module, sources, liberty)

    def _prepare_fpga(
        self, top: str, sources: list[str], part_number: str | None,
    ) -> ToolInput:
        family = self._detect_fpga_family(part_number)
        synth_cmd = self._FPGA_FAMILIES[family].format(top=top)
        read_rtl = "read_verilog -sv " + " ".join(sources)
        lines = [
            f"# FPGA synthesis — family={family} part={part_number or 'unspecified'}",
            read_rtl, "proc", "opt", "memory -nomap", "opt_clean", synth_cmd,
        ]
        script = "\n".join(lines) + "\n"
        return ToolInput(
            files={"synth_fpga.ys": script.encode("utf-8")},
            command_key="yosys.synth",
            argv_positionals=("synth_fpga.ys",),
        )

    def _prepare_asic(
        self, top: str, sources: list[str], liberty: bytes | None,
    ) -> ToolInput:
        lines = [
            f"# ASIC synthesis — top={top}",
            "read_verilog -sv " + " ".join(sources),
        ]
        if liberty is not None:
            lines.insert(1, "read_liberty -lib cells.lib")
        lines.extend(["proc", "opt", "memory -nomap", "opt_clean",
                       f"synth -top {top}", "stat", f"write_verilog {top}_netlist.v"])
        script = "\n".join(lines) + "\n"
        files: dict[str, bytes] = {"synth.ys": script.encode("utf-8")}
        if liberty is not None:
            files["cells.lib"] = liberty
        return ToolInput(
            files=files, command_key="yosys.synth",
            argv_positionals=("synth.ys",),
        )

    def parse_metrics(self, files: dict[str, bytes], *, top_module: str) -> ParsedMetrics:
        metrics: dict[str, object] = {}
        # 解析 stat.rpt
        stat_text = ""
        for name in ("stat.rpt", "synth_stat.rpt"):
            if name in files:
                stat_text = files[name].decode("utf-8", errors="replace")
                break
        if stat_text:
            m = re.search(r"Number of cells:\s+(\d+)", stat_text)
            if m:
                metrics["cells"] = int(m.group(1))
            m = re.search(r"Chip area for (?:module|top).*?:\s+([\d.]+)", stat_text)
            if m:
                metrics["area_um2"] = float(m.group(1))
        # 解析 Yosys log 中的 FPGA 资源
        log_text = ""
        for name in ("yosys.log", "synth.log"):
            if name in files:
                log_text = files[name].decode("utf-8", errors="replace")
                break
        if log_text:
            for pattern, key in [
                (r"Number of LUTs:\s+(\d+)", "lut_used"),
                (r"Number of FFs:\s+(\d+)", "ff_used"),
                (r"Number of BRAMs:\s+(\d+)", "bram_used"),
            ]:
                m = re.search(pattern, log_text)
                if m:
                    metrics[key] = int(m.group(1))
        return ParsedMetrics.model_validate(metrics)

    def classify_artifacts(self, files: dict[str, bytes]) -> list[ArtifactClassification]:
        results = []
        for name in files:
            kind = _yosys_artifact_kind(name)
            results.append(ArtifactClassification(filename=name, kind=kind))
        return results

    @staticmethod
    def _detect_fpga_family(part_number: str | None) -> str:
        if not part_number:
            return "generic"
        pn = part_number.lower()
        if pn.startswith(("xc7a", "xc7k", "xc7v", "xc7z", "xc7s")):
            return "xc7"
        if pn.startswith(("xcu", "xcku", "xcvu", "xczu")):
            return "xcu"
        if pn.startswith(("ice40", "hx", "lp", "u")):
            return "ice40"
        if pn.startswith(("ecp5", "lfe5")):
            return "ecp5"
        return "generic"


# ---------------------------------------------------------------------------
# OpenROAD ToolAdapter
# ---------------------------------------------------------------------------


class OpenROADToolAdapter:
    """OpenROAD 物理实现工具适配器。"""

    tool_name = "openroad"

    def prepare_inputs(
        self,
        *,
        top_module: str,
        sources: list[str],
        workspace_path: Path,
        constraints: dict[str, bytes] | None = None,
        pdk_files: dict[str, bytes] | None = None,
        utilization: float = 30.0,
        clock_period_ns: float = 10.0,
        **kwargs: object,
    ) -> ToolInput:
        config_lines = [
            f"set TOP {top_module}",
            f"set UTILIZATION {utilization}",
            f"set CLOCK_PERIOD {clock_period_ns}",
        ]
        if pdk_files:
            lefs = [n for n in pdk_files if n.endswith(".lef")]
            libs = [n for n in pdk_files if n.endswith(".lib")]
            if lefs:
                config_lines.append(f"set LEFS \"{' '.join(lefs)}\"")
            if libs:
                config_lines.append(f"set LIBS \"{' '.join(libs)}\"")
        config = "\n".join(config_lines) + "\n"
        files: dict[str, bytes] = {"config.tcl": config.encode("utf-8")}
        if pdk_files:
            files.update(pdk_files)
        return ToolInput(
            files=files, command_key="openroad.flow",
            argv_positionals=("flow.tcl",), timeout_s=3600.0,
        )

    def parse_metrics(self, files: dict[str, bytes], *, top_module: str) -> ParsedMetrics:
        metrics: dict[str, object] = {}
        for name, content in files.items():
            text = content.decode("utf-8", errors="replace")
            if "report_area" in name or name == "area.rpt":
                m = re.search(r"Design area\s+([\d.]+)\s+(?:u\^2|um\^2)", text)
                if m:
                    metrics["area_um2"] = float(m.group(1))
            if "report_timing" in name or "sta" in name:
                m = re.search(r"worst slack\s+([\d.eE+-]+)", text, re.I)
                if m:
                    metrics["wns_ns"] = float(m.group(1))
            if "report_drc" in name or "drc" in name:
                m = re.search(r"(?:number of violations|total drc violations)\s*[:=]\s*(\d+)", text, re.I)
                if m:
                    metrics["drc_violations"] = int(m.group(1))
        return ParsedMetrics.model_validate(metrics)

    def classify_artifacts(self, files: dict[str, bytes]) -> list[ArtifactClassification]:
        results = []
        for name in files:
            kind = _openroad_artifact_kind(name)
            results.append(ArtifactClassification(filename=name, kind=kind))
        return results


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------


def _yosys_artifact_kind(filename: str) -> ArtifactKind:
    suffix = Path(filename).suffix.lower()
    mapping = {
        ".v": ArtifactKind.NETLIST, ".json": ArtifactKind.NETLIST,
        ".edif": ArtifactKind.NETLIST, ".blif": ArtifactKind.NETLIST,
        ".rpt": ArtifactKind.REPORT, ".log": ArtifactKind.REPORT,
        ".ys": ArtifactKind.REPORT, ".lib": ArtifactKind.REPORT,
    }
    return mapping.get(suffix, ArtifactKind.REPORT)


def _openroad_artifact_kind(filename: str) -> ArtifactKind:
    suffix = Path(filename).suffix.lower()
    name = Path(filename).stem.lower()
    if suffix == ".def":
        return ArtifactKind.DEF
    if suffix in (".gds", ".gds2"):
        return ArtifactKind.GDS
    if suffix == ".odb":
        return ArtifactKind.PLACEMENT
    if suffix == ".spef":
        return ArtifactKind.SPEF
    if "timing" in name or "sta" in name:
        return ArtifactKind.TIMING
    if "drc" in name:
        return ArtifactKind.DRC
    return ArtifactKind.REPORT


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------

_TOOL_ADAPTERS: dict[str, ToolAdapter] = {
    "yosys": YosysToolAdapter(),
    "openroad": OpenROADToolAdapter(),
}


def get_tool_adapter(tool_name: str) -> ToolAdapter | None:
    return _TOOL_ADAPTERS.get(tool_name)


def register_tool_adapter(tool_name: str, adapter: ToolAdapter) -> None:
    _TOOL_ADAPTERS[tool_name] = adapter
