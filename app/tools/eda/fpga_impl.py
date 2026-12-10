"""FPGA 实现流模型：目标配置、实现请求、实现报告。

设计原则：
- FPGATargetConfig 描述器件、约束和工具选择
- FPGAImplementationRequest 绑定 Design + Revision + Target + Flow
- FPGAImplementationReport 记录执行结果，signoff 恒为 False
- 资源利用率只从工具报告文件解析，不自行估算
"""
from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.artifacts import ArtifactRef
from app.tools.eda.evidence import EDAStatus, ReportLine


class FPGAVendor(StrEnum):
    """FPGA 厂商。"""

    XILINX = "xilinx"
    INTEL = "intel"
    LATTICE = "lattice"


class FPGAFamily(StrEnum):
    """常见 FPGA 器件族（示例，不穷举）。"""

    ARTIX_7 = "artix7"
    KINTEX_7 = "kintex7"
    ZYNQ_7000 = "zynq7000"
    ULTRASCALE = "ultrascale"
    CYCLONE_V = "cyclonev"
    CYCLONE_10 = "cyclone10"
    ICE40 = "ice40"
    ECP5 = "ecp5"


class FPGATargetConfig(BaseModel):
    """FPGA 目标配置。

    描述一次 FPGA 实现的器件选择和约束条件。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    vendor: FPGAVendor
    family: FPGAFamily | None = None
    part_number: str = Field(min_length=1, max_length=128)
    #: 引脚约束文件（PCF/XDC/SDC）
    pin_constraints: ArtifactRef | None = None
    #: 时序约束
    timing_constraints: ArtifactRef | None = None
    #: 时钟频率（MHz，仅作为参考，实际由约束文件决定）
    target_frequency_mhz: float | None = Field(default=None, gt=0, le=10000)
    #: 额外工具参数（只允许简单 token，不拼接任意字符串）
    tool_options: dict[str, str] = Field(default_factory=dict)


class FPGAImplementationRequest(BaseModel):
    """FPGA 实现请求。

    绑定 Design Revision + Target Config + Flow 选择。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    design_id: str
    revision_id: str
    target: FPGATargetConfig
    flow_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    #: 综合产物（来自上游 SynthesisAdapter）
    synthesis_artifact: ArtifactRef | None = None
    #: RTL 源文件包
    rtl_bundle: ArtifactRef | None = None
    top_module: str = Field(min_length=1, max_length=128)


class FPGAResourceUtilization(BaseModel):
    """FPGA 资源利用率。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    lut_total: int | None = Field(default=None, ge=0)
    lut_used: int | None = Field(default=None, ge=0)
    ff_total: int | None = Field(default=None, ge=0)
    ff_used: int | None = Field(default=None, ge=0)
    bram_total: int | None = Field(default=None, ge=0)
    bram_used: int | None = Field(default=None, ge=0)
    dsp_total: int | None = Field(default=None, ge=0)
    dsp_used: int | None = Field(default=None, ge=0)
    io_total: int | None = Field(default=None, ge=0)
    io_used: int | None = Field(default=None, ge=0)

    @property
    def lut_fraction(self) -> float | None:
        if self.lut_used is not None and self.lut_total and self.lut_total > 0:
            return self.lut_used / self.lut_total
        return None


class FPGATimingResult(BaseModel):
    """FPGA 时序结果摘要。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    met: bool | None = None
    wns_ns: float | None = None
    tns_ns: float | None = None
    clock_period_ns: float | None = Field(default=None, gt=0)
    max_frequency_mhz: float | None = Field(default=None, gt=0)


class FPGAImplementationReport(BaseModel):
    """FPGA 实现报告。signoff 恒为 False。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    status: EDAStatus
    run_id: str
    design_id: str
    revision_id: str
    flow_id: str
    tool: str
    part_number: str
    isolation: str
    reason: str = ""
    # 资源利用率
    utilization: FPGAResourceUtilization | None = None
    # 时序
    timing: FPGATimingResult | None = None
    # 产物
    artifacts: dict[str, ArtifactRef] = Field(default_factory=dict)
    # 证据
    evidence: dict[str, ReportLine] = Field(default_factory=dict)
    # 各阶段状态
    stage_results: dict[str, EDAStatus] = Field(default_factory=dict)
