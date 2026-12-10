"""ASIC 实现流模型：目标配置、实现请求、实现报告。

设计原则：
- ASICTargetConfig 描述 PDK、标准单元库、工艺角和约束
- ASICImplementationRequest 绑定 Design + Revision + Target + Flow
- ASICImplementationReport 记录执行结果，signoff 恒为 False
- PPA 指标只从工具报告文件解析，不自行估算
- PDK 和工艺文件作为受控资源管理
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.artifacts import ArtifactRef
from app.tools.eda.evidence import EDAStatus, ReportLine


class ASICTargetConfig(BaseModel):
    """ASIC 目标配置。

    描述一次 ASIC 实现的 PDK、标准单元库和约束条件。
    PDK 文件引用必须是 ArtifactRef，不直接存路径（安全红线）。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    process_node: str = Field(min_length=1, max_length=64, description="如 sky130, gf180")
    pdk_name: str = Field(min_length=1, max_length=64)
    # 标准单元库
    liberty: ArtifactRef = Field(description="标准单元时序库 (.lib)")
    tech_lef: ArtifactRef = Field(description="技术 LEF")
    cell_lefs: tuple[ArtifactRef, ...] = Field(min_length=1, max_length=32)
    gds_files: tuple[ArtifactRef, ...] = Field(default=(), max_length=64)
    # 约束
    sdc: ArtifactRef | None = None
    # 物理约束
    utilization_pct: float = Field(default=30.0, ge=1.0, le=95.0)
    core_space_um: float = Field(default=5.0, gt=0)
    # 时序
    clock_period_ns: float = Field(default=10.0, gt=0, le=1e6)
    clock_port: str = Field(default="clk", pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    # 工艺角
    operating_corner: str = Field(default="tt", max_length=32)
    # 额外工具参数
    tool_options: dict[str, str] = Field(default_factory=dict)


class ASICImplementationRequest(BaseModel):
    """ASIC 实现请求。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    design_id: str
    revision_id: str
    target: ASICTargetConfig
    flow_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    #: 综合产物
    synthesis_artifact: ArtifactRef | None = None
    #: RTL 源文件包
    rtl_bundle: ArtifactRef | None = None
    top_module: str = Field(min_length=1, max_length=128)


class ASICPPAMetrics(BaseModel):
    """ASIC PPA 指标摘要。只从工具报告解析，不自行估算。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    # 面积
    area_um2: float | None = Field(default=None, ge=0)
    # 时序
    wns_ns: float | None = None
    tns_ns: float | None = None
    frequency_mhz: float | None = Field(default=None, gt=0)
    # 功耗
    total_power_mw: float | None = Field(default=None, ge=0)
    dynamic_power_mw: float | None = Field(default=None, ge=0)
    leakage_power_mw: float | None = Field(default=None, ge=0)
    # 布线
    wirelength_um: float | None = Field(default=None, ge=0)
    congestion_pct: float | None = Field(default=None, ge=0, le=100)
    # 单元统计
    total_cells: int | None = Field(default=None, ge=0)
    # DRC
    drc_violations: int | None = Field(default=None, ge=0)


class ASICImplementationReport(BaseModel):
    """ASIC 实现报告。signoff 恒为 False。

    GDSII 生成不等于 Sign-off 完成（红线 8/9）。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    status: EDAStatus
    run_id: str
    design_id: str
    revision_id: str
    flow_id: str
    tool: str
    process_node: str
    pdk_name: str
    isolation: str
    reason: str = ""
    # PPA
    ppa: ASICPPAMetrics | None = None
    # 产物
    artifacts: dict[str, ArtifactRef] = Field(default_factory=dict)
    # 证据
    evidence: dict[str, ReportLine] = Field(default_factory=dict)
    # 各阶段状态
    stage_results: dict[str, EDAStatus] = Field(default_factory=dict)
    # 时序分析范围说明
    timing_scope: str = "single_corner_global_route_estimate"
