"""内置 Implementation Flow 登记：FPGA 和 ASIC 标准流程。

每个 Flow 定义 Stage 集合、依赖关系和工具选择条件。
Flow 不绑定具体工具——调度器根据 Capability Registry 查找候选工具。

开源链路：
- FPGA: Yosys → nextpnr → (Timing) → (Bitstream)
- ASIC: Yosys → OpenROAD → OpenSTA

商业链路：
- FPGA: Vivado 一体化 / Quartus 一体化
- ASIC: DC → Innovus → PrimeTime / Genus → Fusion Compiler → Tempus
"""
from __future__ import annotations

from app.tools.eda.capability import EDATarget, ToolCategory
from app.tools.eda.flow_definition import (
    FlowDomain,
    FlowPort,
    FlowStage,
    FlowStageEdge,
    ImplementationFlow,
)
from app.workflow.unified.models import StageKind

# ---------------------------------------------------------------------------
# 公共端口定义
# ---------------------------------------------------------------------------

_RTL_IN = FlowPort(name="rtl_sources", artifact_type="rtl-bundle", required=False)
_NETLIST_OUT = FlowPort(name="netlist", artifact_type="gate-netlist")
_NETLIST_IN = FlowPort(name="netlist", artifact_type="gate-netlist")
_LIBERTY_IN = FlowPort(name="liberty", artifact_type="liberty-lib", required=False)
_LEF_IN = FlowPort(name="lef", artifact_type="lef-lib", required=False)
_SDC_IN = FlowPort(name="sdc", artifact_type="sdc-constraint", required=False)
_XDC_IN = FlowPort(name="xdc", artifact_type="xdc-constraint", required=False)
_TIMING_RPT = FlowPort(name="timing_report", artifact_type="timing-report")
_AREA_RPT = FlowPort(name="area_report", artifact_type="area-report")
_UTIL_RPT = FlowPort(name="utilization_report", artifact_type="utilization-report")
_PLACE_RPT = FlowPort(name="placement_report", artifact_type="placement-report")
_ROUTE_RPT = FlowPort(name="routing_report", artifact_type="routing-report")
_DEF_OUT = FlowPort(name="def_", artifact_type="def-layout")
_DEF_IN = FlowPort(name="def_", artifact_type="def-layout", required=False)
_GDS_OUT = FlowPort(name="gds", artifact_type="gds-layout")
_SPEF_OUT = FlowPort(name="spef", artifact_type="spef-parasitic")
_BITSTREAM_OUT = FlowPort(name="bitstream", artifact_type="bitstream")
_POWER_RPT = FlowPort(name="power_report", artifact_type="power-report")
_DRC_RPT = FlowPort(name="drc_report", artifact_type="drc-report")
_LVS_RPT = FlowPort(name="lvs_report", artifact_type="lvs-report")
_PPA_RPT = FlowPort(name="ppa_report", artifact_type="ppa-report")

# ---------------------------------------------------------------------------
# FPGA 开源 Flow: Yosys → nextpnr
# ---------------------------------------------------------------------------

FPGA_OPEN_SOURCE_FLOW = ImplementationFlow(
    flow_id="fpga-opensource",
    display_name="FPGA Open-Source Flow (Yosys + nextpnr)",
    domain=FlowDomain.FPGA,
    version=1,
    description="Yosys 综合 → nextpnr 布局布线；时序分析和比特流取决于工具可用性",
    stages=(
        FlowStage(
            stage_id="synth",
            kind=StageKind.SYNTHESIS,
            inputs=(FlowPort(name="rtl_sources", artifact_type="rtl-bundle", required=False),),
            outputs=(_NETLIST_OUT, _AREA_RPT),
            tool_category=ToolCategory.SYNTHESIS,
            tool_target=EDATarget.FPGA,
            description="Yosys FPGA 综合",
        ),
        FlowStage(
            stage_id="place",
            kind=StageKind.PLACEMENT,
            inputs=(
                _NETLIST_IN,
                FlowPort(name="xdc", artifact_type="xdc-constraint", required=False),
            ),
            outputs=(_NETLIST_OUT, _PLACE_RPT, _UTIL_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.FPGA,
            description="nextpnr 布局",
        ),
        FlowStage(
            stage_id="route",
            kind=StageKind.ROUTING,
            inputs=(_NETLIST_IN,),
            outputs=(_NETLIST_OUT, _ROUTE_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.FPGA,
            description="nextpnr 布线",
        ),
    ),
    edges=(
        FlowStageEdge(
            upstream="synth", downstream="place",
            output_port="netlist", input_port="netlist",
        ),
        FlowStageEdge(
            upstream="place", downstream="route",
            output_port="netlist", input_port="netlist",
        ),
    ),
)

# ---------------------------------------------------------------------------
# FPGA 商业 Vivado Flow
# ---------------------------------------------------------------------------

FPGA_VIVADO_FLOW = ImplementationFlow(
    flow_id="fpga-vivado",
    display_name="FPGA Vivado Flow (Synthesis → Bitstream)",
    domain=FlowDomain.FPGA,
    version=1,
    description="Vivado 完整实现流程：综合 → 布局 → 布线 → 时序 → 比特流",
    stages=(
        FlowStage(
            stage_id="synth",
            kind=StageKind.SYNTHESIS,
            inputs=(_RTL_IN,),
            outputs=(_NETLIST_OUT, _UTIL_RPT),
            tool_category=ToolCategory.SYNTHESIS,
            tool_target=EDATarget.FPGA,
            description="Vivado Synthesis",
        ),
        FlowStage(
            stage_id="place",
            kind=StageKind.PLACEMENT,
            inputs=(_NETLIST_IN,),
            outputs=(_NETLIST_OUT, _PLACE_RPT, _UTIL_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.FPGA,
            description="Vivado Placement",
        ),
        FlowStage(
            stage_id="route",
            kind=StageKind.ROUTING,
            inputs=(_NETLIST_IN,),
            outputs=(_NETLIST_OUT, _ROUTE_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.FPGA,
            description="Vivado Routing",
        ),
        FlowStage(
            stage_id="timing",
            kind=StageKind.STA,
            inputs=(_NETLIST_IN,),
            outputs=(_TIMING_RPT,),
            tool_category=ToolCategory.STATIC_TIMING,
            tool_target=EDATarget.FPGA,
            description="Vivado Timing Analysis",
        ),
        FlowStage(
            stage_id="bitstream",
            kind=StageKind.BITSTREAM,
            inputs=(),
            outputs=(_BITSTREAM_OUT,),
            tool_category=ToolCategory.BITSTREAM,
            tool_target=EDATarget.FPGA,
            description="Vivado Bitstream Generation",
        ),
    ),
    edges=(
        FlowStageEdge(upstream="synth", downstream="place", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="place", downstream="route", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="route", downstream="timing", output_port="netlist", input_port="netlist"),
    ),
)

# ---------------------------------------------------------------------------
# FPGA 商业 Quartus Flow
# ---------------------------------------------------------------------------

FPGA_QUARTUS_FLOW = ImplementationFlow(
    flow_id="fpga-quartus",
    display_name="FPGA Quartus Flow (Analysis → Programming)",
    domain=FlowDomain.FPGA,
    version=1,
    description="Quartus 完整实现流程：综合 → Fitter → 时序 → 编程文件",
    stages=(
        FlowStage(
            stage_id="synth",
            kind=StageKind.SYNTHESIS,
            inputs=(_RTL_IN,),
            outputs=(_NETLIST_OUT, _UTIL_RPT),
            tool_category=ToolCategory.SYNTHESIS,
            tool_target=EDATarget.FPGA,
            description="Quartus Analysis & Synthesis",
        ),
        FlowStage(
            stage_id="fitter",
            kind=StageKind.PLACEMENT,
            inputs=(_NETLIST_IN,),
            outputs=(_NETLIST_OUT, _PLACE_RPT, _UTIL_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.FPGA,
            description="Quartus Fitter (Placement + Routing)",
        ),
        FlowStage(
            stage_id="timing",
            kind=StageKind.STA,
            inputs=(_NETLIST_IN,),
            outputs=(_TIMING_RPT,),
            tool_category=ToolCategory.STATIC_TIMING,
            tool_target=EDATarget.FPGA,
            description="Quartus Timing Analysis",
        ),
        FlowStage(
            stage_id="assembler",
            kind=StageKind.BITSTREAM,
            inputs=(),
            outputs=(_BITSTREAM_OUT,),
            tool_category=ToolCategory.BITSTREAM,
            tool_target=EDATarget.FPGA,
            description="Quartus Assembler (Programming File)",
        ),
    ),
    edges=(
        FlowStageEdge(upstream="synth", downstream="fitter", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="fitter", downstream="timing", output_port="netlist", input_port="netlist"),
    ),
)

# ---------------------------------------------------------------------------
# ASIC 开源 Flow: Yosys → OpenROAD → OpenSTA
# ---------------------------------------------------------------------------

ASIC_OPEN_SOURCE_FLOW = ImplementationFlow(
    flow_id="asic-opensource",
    display_name="ASIC Open-Source Flow (Yosys + OpenROAD + OpenSTA)",
    domain=FlowDomain.ASIC,
    version=1,
    description="Yosys 综合 → OpenROAD 物理实现 → OpenSTA 时序分析；演示级，非签核",
    stages=(
        FlowStage(
            stage_id="synth",
            kind=StageKind.SYNTHESIS,
            inputs=(
                _RTL_IN,
                _LIBERTY_IN,
            ),
            outputs=(_NETLIST_OUT, _AREA_RPT),
            tool_category=ToolCategory.SYNTHESIS,
            tool_target=EDATarget.ASIC,
            description="Yosys ASIC 综合",
        ),
        FlowStage(
            stage_id="backend",
            kind=StageKind.OPENROAD,
            inputs=(
                _NETLIST_IN,
                _LEF_IN,
                _LIBERTY_IN,
                _SDC_IN,
            ),
            outputs=(_NETLIST_OUT, _DEF_OUT, _PLACE_RPT, _ROUTE_RPT, _TIMING_RPT, _GDS_OUT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.ASIC,
            description="OpenROAD 物理实现（floorplan → place → cts → route → gds）",
        ),
        FlowStage(
            stage_id="sta",
            kind=StageKind.STA,
            inputs=(
                _NETLIST_IN,
                _LIBERTY_IN,
                _SDC_IN,
            ),
            outputs=(_TIMING_RPT,),
            tool_category=ToolCategory.STATIC_TIMING,
            tool_target=EDATarget.ASIC,
            description="OpenSTA 静态时序分析",
        ),
    ),
    edges=(
        FlowStageEdge(upstream="synth", downstream="backend", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="backend", downstream="sta", output_port="netlist", input_port="netlist"),
    ),
)

# ---------------------------------------------------------------------------
# ASIC ORFS Flow: 唯一有真实容器执行证据的开源 ASIC 链路（Phase 12）
#
# 与 ``asic-opensource`` 的区别不是命名修饰：本 flow 的六个 stage 与
# ``app.tools.eda.orfs.ORFS_TARGETS`` 一一对应，由 ``OrfsRunner`` 逐阶段驱动
# ORFS 自带的 ``make`` 目标；``asic-opensource`` 走的是自研 Tcl 拼装，
# 至今没有产生过一份真实报告。两者产物口径不同，因此不共用 stage 定义。
#
# 不声明 ``lvs_report`` 输出：本轮只跑了详细布线器 DRC，没有跑 Calibre/KLayout
# DRC/LVS，声明出来即是伪造能力。
# ---------------------------------------------------------------------------

ASIC_ORFS_FLOW = ImplementationFlow(
    flow_id="asic-orfs",
    display_name="ASIC ORFS Flow (OpenROAD-flow-scripts)",
    domain=FlowDomain.ASIC,
    version=1,
    description=(
        "ORFS 平台六阶段：synth → floorplan → place → cts → route → finish；"
        "PDK 由镜像内平台目录提供，演示级非签核"
    ),
    stages=(
        FlowStage(
            stage_id="synth",
            kind=StageKind.SYNTHESIS,
            inputs=(_RTL_IN,),
            outputs=(_NETLIST_OUT, _AREA_RPT),
            tool_category=ToolCategory.SYNTHESIS,
            tool_target=EDATarget.ASIC,
            description="ORFS 1_5_1_yosys：RTL 综合为门级网表",
        ),
        FlowStage(
            stage_id="floorplan",
            kind=StageKind.FLOORPLAN,
            inputs=(_NETLIST_IN, _SDC_IN),
            outputs=(_NETLIST_OUT, _PLACE_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.ASIC,
            description="ORFS 2_1_1：初始化电源网与 I/O 环、核心尺寸",
        ),
        FlowStage(
            stage_id="place",
            kind=StageKind.PLACEMENT,
            inputs=(_NETLIST_IN, _SDC_IN),
            outputs=(_NETLIST_OUT, _PLACE_RPT, _UTIL_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.ASIC,
            description="ORFS 3_1：全局布局与详细合法化",
        ),
        FlowStage(
            stage_id="cts",
            kind=StageKind.CTS,
            inputs=(_NETLIST_IN,),
            outputs=(_NETLIST_OUT, _PLACE_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.ASIC,
            description="ORFS 4_1：时钟树综合与缓冲插入",
        ),
        FlowStage(
            stage_id="route",
            kind=StageKind.ROUTING,
            inputs=(_NETLIST_IN,),
            outputs=(_NETLIST_OUT, _ROUTE_RPT, _SPEF_OUT, _DRC_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.ASIC,
            description="ORFS 5_3：全局布线、详细布线与寄生提取",
        ),
        FlowStage(
            stage_id="finish",
            kind=StageKind.OPENROAD,
            inputs=(_NETLIST_IN,),
            outputs=(_GDS_OUT, _DEF_OUT, _TIMING_RPT, _POWER_RPT, _PPA_RPT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.ASIC,
            description="ORFS 6_1：filler/tap、金属填充、GDS 导出与 PPA 汇总",
        ),
    ),
    edges=(
        FlowStageEdge(upstream="synth", downstream="floorplan", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="floorplan", downstream="place", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="place", downstream="cts", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="cts", downstream="route", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="route", downstream="finish", output_port="netlist", input_port="netlist"),
    ),
)

# ---------------------------------------------------------------------------
# ASIC 商业 Synopsys Flow: DC → Innovus → PrimeTime
# ---------------------------------------------------------------------------

ASIC_SYNOPSYS_FLOW = ImplementationFlow(
    flow_id="asic-synopsys",
    display_name="ASIC Synopsys Flow (DC → Innovus → PrimeTime)",
    domain=FlowDomain.ASIC,
    version=1,
    description="Design Compiler → Fusion Compiler/Innovus → PrimeTime",
    stages=(
        FlowStage(
            stage_id="synth",
            kind=StageKind.SYNTHESIS,
            inputs=(
                _RTL_IN,
                _LIBERTY_IN,
                _SDC_IN,
            ),
            outputs=(_NETLIST_OUT, _AREA_RPT, _TIMING_RPT, _POWER_RPT),
            tool_category=ToolCategory.SYNTHESIS,
            tool_target=EDATarget.ASIC,
            description="Design Compiler 综合",
        ),
        FlowStage(
            stage_id="physical",
            kind=StageKind.OPENROAD,
            inputs=(
                _NETLIST_IN,
                _LEF_IN,
                _LIBERTY_IN,
                _SDC_IN,
            ),
            outputs=(_NETLIST_OUT, _DEF_OUT, _PLACE_RPT, _ROUTE_RPT, _TIMING_RPT, _GDS_OUT, _SPEF_OUT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.ASIC,
            description="Fusion Compiler / Innovus 物理实现",
        ),
        FlowStage(
            stage_id="sta",
            kind=StageKind.STA,
            inputs=(
                _NETLIST_IN,
                _LIBERTY_IN,
                _SDC_IN,
                FlowPort(name="spef", artifact_type="spef-parasitic", required=False),
            ),
            outputs=(_TIMING_RPT,),
            tool_category=ToolCategory.STATIC_TIMING,
            tool_target=EDATarget.ASIC,
            description="PrimeTime Sign-off STA",
        ),
    ),
    edges=(
        FlowStageEdge(upstream="synth", downstream="physical", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="physical", downstream="sta", output_port="netlist", input_port="netlist"),
    ),
)

# ---------------------------------------------------------------------------
# ASIC 商业 Cadence Flow: Genus → Innovus → Tempus
# ---------------------------------------------------------------------------

ASIC_CADENCE_FLOW = ImplementationFlow(
    flow_id="asic-cadence",
    display_name="ASIC Cadence Flow (Genus → Innovus → Tempus)",
    domain=FlowDomain.ASIC,
    version=1,
    description="Genus → Innovus → Tempus",
    stages=(
        FlowStage(
            stage_id="synth",
            kind=StageKind.SYNTHESIS,
            inputs=(
                _RTL_IN,
                _LIBERTY_IN,
                _SDC_IN,
            ),
            outputs=(_NETLIST_OUT, _AREA_RPT, _TIMING_RPT, _POWER_RPT),
            tool_category=ToolCategory.SYNTHESIS,
            tool_target=EDATarget.ASIC,
            description="Genus 综合",
        ),
        FlowStage(
            stage_id="physical",
            kind=StageKind.OPENROAD,
            inputs=(
                _NETLIST_IN,
                _LEF_IN,
                _LIBERTY_IN,
                _SDC_IN,
            ),
            outputs=(_NETLIST_OUT, _DEF_OUT, _PLACE_RPT, _ROUTE_RPT, _TIMING_RPT, _GDS_OUT, _SPEF_OUT),
            tool_category=ToolCategory.PLACE_AND_ROUTE,
            tool_target=EDATarget.ASIC,
            description="Innovus 物理实现",
        ),
        FlowStage(
            stage_id="sta",
            kind=StageKind.STA,
            inputs=(
                _NETLIST_IN,
                _LIBERTY_IN,
                _SDC_IN,
                FlowPort(name="spef", artifact_type="spef-parasitic", required=False),
            ),
            outputs=(_TIMING_RPT,),
            tool_category=ToolCategory.STATIC_TIMING,
            tool_target=EDATarget.ASIC,
            description="Tempus Sign-off STA",
        ),
    ),
    edges=(
        FlowStageEdge(upstream="synth", downstream="physical", output_port="netlist", input_port="netlist"),
        FlowStageEdge(upstream="physical", downstream="sta", output_port="netlist", input_port="netlist"),
    ),
)


# ---------------------------------------------------------------------------
# Flow 注册表
# ---------------------------------------------------------------------------

BUILTIN_FLOWS: tuple[ImplementationFlow, ...] = (
    FPGA_OPEN_SOURCE_FLOW,
    FPGA_VIVADO_FLOW,
    FPGA_QUARTUS_FLOW,
    ASIC_ORFS_FLOW,
    ASIC_OPEN_SOURCE_FLOW,
    ASIC_SYNOPSYS_FLOW,
    ASIC_CADENCE_FLOW,
)

_FLOW_INDEX: dict[str, ImplementationFlow] = {
    f.flow_id: f for f in BUILTIN_FLOWS
}

# Only flows with a supported run configuration and dispatch path are selectable.
RUN_CONFIGURABLE_FLOWS = (ASIC_ORFS_FLOW,)


def find_flow(flow_id: str) -> ImplementationFlow:
    """按 flow_id 查找 Flow 定义。"""
    flow = _FLOW_INDEX.get(flow_id)
    if flow is None:
        available = sorted(_FLOW_INDEX)
        raise KeyError(f"未知的 Implementation Flow: {flow_id}（可用: {available}）")
    return flow


def list_flows() -> list[ImplementationFlow]:
    """列出所有已登记的 Flow。"""
    return list(BUILTIN_FLOWS)


def list_flows_by_domain(domain: FlowDomain) -> list[ImplementationFlow]:
    """按域筛选 Flow。"""
    return [f for f in BUILTIN_FLOWS if f.domain == domain]
