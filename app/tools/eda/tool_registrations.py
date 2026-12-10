"""内置 EDA 工具能力登记。

所有工具的理论能力在此静态声明。实际可用性由 probe() + license check 决定。
登记不等于授权执行——白名单、License、隔离环境三层检查不变。
"""
from __future__ import annotations

from app.tools.eda.capability import (
    ArtifactProduction,
    EDATarget,
    InputRequirement,
    ToolCapability,
    ToolCategory,
    ToolRegistration,
)
from app.workflow.unified.models import StageKind

# ---------------------------------------------------------------------------
# 公共输入/产物定义（复用，减少重复）
# ---------------------------------------------------------------------------

_RTL_INPUT = InputRequirement(
    name="rtl_sources", required=True,
    description="SystemVerilog / Verilog 源文件",
    extensions=(".sv", ".v", ".vhd"),
)
_LIBERTY_INPUT = InputRequirement(
    name="liberty", required=True,
    description="标准单元时序库",
    extensions=(".lib",),
)
_SDC_INPUT = InputRequirement(
    name="sdc", required=False,
    description="SDC 时序约束",
    extensions=(".sdc",),
)
_XDC_INPUT = InputRequirement(
    name="xdc", required=False,
    description="Xilinx FPGA 约束文件",
    extensions=(".xdc",),
)
_LEF_INPUT = InputRequirement(
    name="lef", required=True,
    description="LEF 物理描述",
    extensions=(".lef",),
)
_NETLIST_INPUT = InputRequirement(
    name="netlist", required=True,
    description="门级网表",
    extensions=(".v",),
)
_SPEF_INPUT = InputRequirement(
    name="spef", required=False,
    description="Standard Parasitic Exchange Format",
    extensions=(".spef",),
)
_DEF_INPUT = InputRequirement(
    name="def_", required=False,
    description="Design Exchange Format",
    extensions=(".def",),
)
_PART_INPUT = InputRequirement(
    name="part_number", required=True,
    description="FPGA 器件型号",
)
_GDS_INPUT = InputRequirement(
    name="gds", required=False,
    description="GDSII 版图",
    extensions=(".gds", ".gds2"),
)

_NETLIST_OUTPUT = ArtifactProduction(
    name="netlist", description="门级网表", extensions=(".v",),
)
_TIMING_REPORT = ArtifactProduction(
    name="timing_report", description="时序分析报告", extensions=(".rpt",),
)
_AREA_REPORT = ArtifactProduction(
    name="area_report", description="面积报告", extensions=(".rpt",),
)
_POWER_REPORT = ArtifactProduction(
    name="power_report", description="功耗估算报告", extensions=(".rpt",),
)
_UTILIZATION_REPORT = ArtifactProduction(
    name="utilization_report", description="资源利用率报告", extensions=(".rpt",),
)
_PLACEMENT_REPORT = ArtifactProduction(
    name="placement_report", description="布局报告", extensions=(".rpt", ".odb"),
)
_ROUTING_REPORT = ArtifactProduction(
    name="routing_report", description="布线报告", extensions=(".rpt", ".odb"),
)
_DRC_REPORT = ArtifactProduction(
    name="drc_report", description="DRC 检查报告", extensions=(".rpt",),
)
_LVS_REPORT = ArtifactProduction(
    name="lvs_report", description="LVS 检查报告", extensions=(".rpt",),
)
_GDS_OUTPUT = ArtifactProduction(
    name="gds", description="GDSII 版图", extensions=(".gds",),
)
_DEF_OUTPUT = ArtifactProduction(
    name="def_", description="DEF 设计交换格式", extensions=(".def",),
)
_SPEF_OUTPUT = ArtifactProduction(
    name="spef", description="寄生参数提取", extensions=(".spef",),
)
_BITSTREAM_OUTPUT = ArtifactProduction(
    name="bitstream", description="FPGA 编程文件", extensions=(".bit", ".sof", ".json"),
)
_PPA_REPORT = ArtifactProduction(
    name="ppa_report", description="PPA 汇总（面积/时序/功耗）",
    extensions=(".json", ".rpt"),
)

# ---------------------------------------------------------------------------
# 开源工具
# ---------------------------------------------------------------------------

YOSYS_REGISTRATION = ToolRegistration(
    tool="yosys",
    vendor="yosys",
    display_name="Yosys Open Synthesis Suite",
    category=ToolCategory.SYNTHESIS,
    is_open_source=True,
    capabilities=(
        ToolCapability(
            stage=StageKind.SYNTHESIS,
            targets=(EDATarget.ASIC, EDATarget.FPGA),
            inputs=(_RTL_INPUT,),
            outputs=(_NETLIST_OUTPUT, _AREA_REPORT),
            constraints=(_SDC_INPUT,),
        ),
    ),
    binaries=("yosys",),
    notes="ASIC 需要 Liberty；FPGA 使用 synth_xilinx/synth_ice40",
)

OPENROAD_REGISTRATION = ToolRegistration(
    tool="openroad",
    vendor="openroad",
    display_name="OpenROAD Physical Design",
    category=ToolCategory.PLACE_AND_ROUTE,
    is_open_source=True,
    capabilities=(
        ToolCapability(
            stage=StageKind.OPENROAD,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT, _LEF_INPUT, _LIBERTY_INPUT),
            outputs=(
                _DEF_OUTPUT, _PLACEMENT_REPORT, _ROUTING_REPORT,
                _TIMING_REPORT, _GDS_OUTPUT,
            ),
            constraints=(_SDC_INPUT,),
        ),
    ),
    binaries=("openroad",),
    notes="演示级；覆盖 floorplan→place→cts→route→gds",
)

OPENSTA_REGISTRATION = ToolRegistration(
    tool="opensta",
    vendor="opensta",
    display_name="OpenSTA Static Timing Analysis",
    category=ToolCategory.STATIC_TIMING,
    is_open_source=True,
    capabilities=(
        ToolCapability(
            stage=StageKind.STA,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT, _LIBERTY_INPUT, _SPEF_INPUT),
            outputs=(_TIMING_REPORT,),
            constraints=(_SDC_INPUT,),
        ),
    ),
    binaries=("sta",),
    notes="独立 STA；支持多 corner",
)

NEXTPNR_REGISTRATION = ToolRegistration(
    tool="nextpnr",
    vendor="nextpnr",
    display_name="nextpnr FPGA Place & Route",
    category=ToolCategory.PLACE_AND_ROUTE,
    is_open_source=True,
    capabilities=(
        ToolCapability(
            stage=StageKind.PLACEMENT,
            targets=(EDATarget.FPGA,),
            inputs=(_NETLIST_INPUT,),
            outputs=(_PLACEMENT_REPORT, _UTILIZATION_REPORT),
            constraints=(_XDC_INPUT, InputRequirement(
                name="pcf", description="Pin Constraint Format",
                extensions=(".pcf",),
            )),
        ),
    ),
    binaries=("nextpnr-xilinx", "nextpnr-ice40", "nextpnr-ecp5"),
    notes="按器件族选择不同 binary",
)

# ---------------------------------------------------------------------------
# ORFS 平台（Phase 12）
#
# 它是一个**独立的 flow 驱动入口**，不是 openroad/yosys 的别名：调用方只能给它
# RTL + SDC + 平台名，Liberty / LEF / PDK 全部由镜像内 ``platforms/<pdk>`` 目录
# 提供，因此这里把 liberty/lef 声明为非强制输入（与 OPENROAD_REGISTRATION 不同）。
# ``binaries`` 只列真正由 Agent 拉起的 ``make``：ORFS 镜像里 yosys/openroad
# **不在 PATH**（实测），按 binary 探测它们会得到假 NOT_INSTALLED。
# ---------------------------------------------------------------------------

ORFS_REGISTRATION = ToolRegistration(
    tool="orfs",
    vendor="openroad-flow-scripts",
    display_name="OpenROAD-flow-scripts",
    category=ToolCategory.PLACE_AND_ROUTE,
    is_open_source=True,
    capabilities=(
        ToolCapability(
            stage=StageKind.SYNTHESIS,
            targets=(EDATarget.ASIC,),
            inputs=(_RTL_INPUT,),
            outputs=(_NETLIST_OUTPUT, _AREA_REPORT),
            constraints=(_SDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.FLOORPLAN,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT,),
            outputs=(_NETLIST_OUTPUT, _PLACEMENT_REPORT),
            constraints=(_SDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.PLACEMENT,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT,),
            outputs=(_NETLIST_OUTPUT, _PLACEMENT_REPORT, _UTILIZATION_REPORT),
            constraints=(_SDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.CTS,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT,),
            outputs=(_NETLIST_OUTPUT, _PLACEMENT_REPORT),
            constraints=(_SDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.ROUTING,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT,),
            outputs=(_NETLIST_OUTPUT, _ROUTING_REPORT, _SPEF_OUTPUT, _DRC_REPORT),
            constraints=(_SDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.OPENROAD,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT,),
            outputs=(
                _GDS_OUTPUT, _DEF_OUTPUT, _TIMING_REPORT, _POWER_REPORT, _PPA_REPORT,
            ),
            constraints=(_SDC_INPUT,),
        ),
    ),
    binaries=("make",),
    notes=(
        "演示级（signoff=false）：时序为单 corner，DRC 口径仅覆盖详细布线器；"
        "PDK/Liberty/LEF 由镜像 platforms/<pdk> 目录提供，调用方不需上传"
    ),
)

# ---------------------------------------------------------------------------
# 商业 FPGA 工具
# ---------------------------------------------------------------------------

VIVADO_REGISTRATION = ToolRegistration(
    tool="vivado",
    vendor="xilinx",
    display_name="Xilinx Vivado",
    category=ToolCategory.SYNTHESIS,
    is_open_source=False,
    capabilities=(
        ToolCapability(
            stage=StageKind.SYNTHESIS,
            targets=(EDATarget.FPGA,),
            inputs=(_RTL_INPUT,),
            outputs=(_NETLIST_OUTPUT, _UTILIZATION_REPORT),
            constraints=(_XDC_INPUT, _SDC_INPUT),
        ),
        ToolCapability(
            stage=StageKind.PLACEMENT,
            targets=(EDATarget.FPGA,),
            inputs=(_NETLIST_INPUT,),
            outputs=(_PLACEMENT_REPORT, _UTILIZATION_REPORT),
            constraints=(_XDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.STA,
            targets=(EDATarget.FPGA,),
            inputs=(_NETLIST_INPUT,),
            outputs=(_TIMING_REPORT,),
            constraints=(_XDC_INPUT, _SDC_INPUT),
        ),
        ToolCapability(
            stage=StageKind.BITSTREAM,
            targets=(EDATarget.FPGA,),
            inputs=(_DEF_INPUT,),
            outputs=(_BITSTREAM_OUTPUT,),
        ),
    ),
    license_env_vars=("XILINXD_LICENSE_FILE", "LM_LICENSE_FILE"),
    binaries=("vivado",),
    notes="完整 FPGA 实现流程：综合→布局→布线→时序→比特流",
)

QUARTUS_REGISTRATION = ToolRegistration(
    tool="quartus",
    vendor="intel",
    display_name="Intel Quartus Prime",
    category=ToolCategory.SYNTHESIS,
    is_open_source=False,
    capabilities=(
        ToolCapability(
            stage=StageKind.SYNTHESIS,
            targets=(EDATarget.FPGA,),
            inputs=(_RTL_INPUT,),
            outputs=(_NETLIST_OUTPUT, _UTILIZATION_REPORT),
            constraints=(_SDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.PLACEMENT,
            targets=(EDATarget.FPGA,),
            inputs=(_NETLIST_INPUT,),
            outputs=(_PLACEMENT_REPORT, _UTILIZATION_REPORT),
            constraints=(_SDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.STA,
            targets=(EDATarget.FPGA,),
            inputs=(_NETLIST_INPUT,),
            outputs=(_TIMING_REPORT,),
            constraints=(_SDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.BITSTREAM,
            targets=(EDATarget.FPGA,),
            inputs=(),
            outputs=(_BITSTREAM_OUTPUT,),
        ),
    ),
    license_env_vars=("LM_LICENSE_FILE",),
    binaries=("quartus_sh",),
    notes="Analysis & Synthesis → Fitter → Timing → Assembler",
)

# ---------------------------------------------------------------------------
# 商业 ASIC 工具
# ---------------------------------------------------------------------------

DC_REGISTRATION = ToolRegistration(
    tool="dc",
    vendor="synopsys",
    display_name="Synopsys Design Compiler",
    category=ToolCategory.SYNTHESIS,
    is_open_source=False,
    capabilities=(
        ToolCapability(
            stage=StageKind.SYNTHESIS,
            targets=(EDATarget.ASIC,),
            inputs=(_RTL_INPUT, _LIBERTY_INPUT),
            outputs=(_NETLIST_OUTPUT, _AREA_REPORT, _TIMING_REPORT, _POWER_REPORT),
            constraints=(_SDC_INPUT,),
        ),
    ),
    license_env_vars=("SNPSLMD_LICENSE_FILE", "LM_LICENSE_FILE"),
    binaries=("dc_shell", "dc_shell-t"),
    notes="RTL 综合与技术映射",
)

GENUS_REGISTRATION = ToolRegistration(
    tool="genus",
    vendor="cadence",
    display_name="Cadence Genus",
    category=ToolCategory.SYNTHESIS,
    is_open_source=False,
    capabilities=(
        ToolCapability(
            stage=StageKind.SYNTHESIS,
            targets=(EDATarget.ASIC,),
            inputs=(_RTL_INPUT, _LIBERTY_INPUT),
            outputs=(_NETLIST_OUTPUT, _AREA_REPORT, _TIMING_REPORT, _POWER_REPORT),
            constraints=(_SDC_INPUT,),
        ),
    ),
    license_env_vars=("CDS_LIC_FILE", "LM_LICENSE_FILE"),
    binaries=("genus",),
    notes="RTL 综合与技术映射",
)

FUSION_COMPILER_REGISTRATION = ToolRegistration(
    tool="fusion_compiler",
    vendor="synopsys",
    display_name="Synopsys Fusion Compiler",
    category=ToolCategory.PLACE_AND_ROUTE,
    is_open_source=False,
    capabilities=(
        ToolCapability(
            stage=StageKind.SYNTHESIS,
            targets=(EDATarget.ASIC,),
            inputs=(_RTL_INPUT, _LIBERTY_INPUT),
            outputs=(_NETLIST_OUTPUT, _AREA_REPORT),
            constraints=(_SDC_INPUT,),
        ),
        ToolCapability(
            stage=StageKind.OPENROAD,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT, _LEF_INPUT, _LIBERTY_INPUT),
            outputs=(
                _DEF_OUTPUT, _PLACEMENT_REPORT, _ROUTING_REPORT,
                _TIMING_REPORT, _GDS_OUTPUT,
            ),
            constraints=(_SDC_INPUT,),
        ),
    ),
    license_env_vars=("SNPSLMD_LICENSE_FILE", "LM_LICENSE_FILE"),
    binaries=("fc_shell",),
    notes="综合 + 物理实现一体化",
)

INNOVUS_REGISTRATION = ToolRegistration(
    tool="innovus",
    vendor="cadence",
    display_name="Cadence Innovus",
    category=ToolCategory.PLACE_AND_ROUTE,
    is_open_source=False,
    capabilities=(
        ToolCapability(
            stage=StageKind.OPENROAD,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT, _LEF_INPUT, _LIBERTY_INPUT),
            outputs=(
                _DEF_OUTPUT, _PLACEMENT_REPORT, _ROUTING_REPORT,
                _TIMING_REPORT, _GDS_OUTPUT,
            ),
            constraints=(_SDC_INPUT,),
        ),
    ),
    license_env_vars=("CDS_LIC_FILE", "LM_LICENSE_FILE"),
    binaries=("innovus",),
    notes="物理实现：floorplan→place→cts→route",
)

PRIME_TIME_REGISTRATION = ToolRegistration(
    tool="primetime",
    vendor="synopsys",
    display_name="Synopsys PrimeTime",
    category=ToolCategory.STATIC_TIMING,
    is_open_source=False,
    capabilities=(
        ToolCapability(
            stage=StageKind.STA,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT, _LIBERTY_INPUT, _SPEF_INPUT),
            outputs=(_TIMING_REPORT,),
            constraints=(_SDC_INPUT,),
        ),
    ),
    license_env_vars=("SNPSLMD_LICENSE_FILE", "LM_LICENSE_FILE"),
    binaries=("pt_shell",),
    notes="Sign-off STA；多 corner / multi-mode",
)

TEMPUS_REGISTRATION = ToolRegistration(
    tool="tempus",
    vendor="cadence",
    display_name="Cadence Tempus",
    category=ToolCategory.STATIC_TIMING,
    is_open_source=False,
    capabilities=(
        ToolCapability(
            stage=StageKind.STA,
            targets=(EDATarget.ASIC,),
            inputs=(_NETLIST_INPUT, _LIBERTY_INPUT, _SPEF_INPUT),
            outputs=(_TIMING_REPORT,),
            constraints=(_SDC_INPUT,),
        ),
    ),
    license_env_vars=("CDS_LIC_FILE", "LM_LICENSE_FILE"),
    binaries=("tempus",),
    notes="Sign-off STA",
)

CALIBRE_REGISTRATION = ToolRegistration(
    tool="calibre",
    vendor="siemens",
    display_name="Siemens Calibre",
    category=ToolCategory.PHYSICAL_VERIFICATION,
    is_open_source=False,
    capabilities=(
        ToolCapability(
            stage=StageKind.DRC,
            targets=(EDATarget.ASIC,),
            inputs=(_GDS_INPUT, _LEF_INPUT),
            outputs=(_DRC_REPORT,),
        ),
        ToolCapability(
            stage=StageKind.LVS,
            targets=(EDATarget.ASIC,),
            inputs=(_GDS_INPUT, _NETLIST_INPUT),
            outputs=(_LVS_REPORT,),
        ),
    ),
    license_env_vars=("SCL_LICENSE_FILE", "LM_LICENSE_FILE"),
    binaries=("calibre",),
    notes="DRC + LVS 物理验证",
)


# ---------------------------------------------------------------------------
# 批量注册
# ---------------------------------------------------------------------------

BUILTIN_TOOLS: tuple[ToolRegistration, ...] = (
    # 开源
    YOSYS_REGISTRATION,
    OPENROAD_REGISTRATION,
    OPENSTA_REGISTRATION,
    NEXTPNR_REGISTRATION,
    # 开源 ASIC 完整 flow（Phase 12，唯一有真实容器执行证据的一条）
    ORFS_REGISTRATION,
    # 商业 FPGA
    VIVADO_REGISTRATION,
    QUARTUS_REGISTRATION,
    # 商业 ASIC 综合
    DC_REGISTRATION,
    GENUS_REGISTRATION,
    # 商业 ASIC 物理实现
    FUSION_COMPILER_REGISTRATION,
    INNOVUS_REGISTRATION,
    # 商业 STA
    PRIME_TIME_REGISTRATION,
    TEMPUS_REGISTRATION,
    # 商业物理验证
    CALIBRE_REGISTRATION,
)


def register_builtin_tools() -> None:
    """将所有内置工具注册到全局 Capability Registry。"""
    from app.tools.eda.capability import get_registry

    registry = get_registry()
    for tool in BUILTIN_TOOLS:
        registry.register(tool)
