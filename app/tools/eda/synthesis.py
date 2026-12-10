"""综合适配器核心：模型、协议与调度入口。

设计原则：
- 沿用两层适配器体系：本地 EDAAdapter（开源）+ 远程 McpBridgeAdapter（商业）
- 综合结果只读工具报告文件，signoff 恒为 False
- 工具缺失 → NOT_INSTALLED，许可缺失 → LICENSE_UNAVAILABLE
- 所有进程走白名单命令，shell=False
"""
from __future__ import annotations

from enum import StrEnum
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from app.models.artifacts import ArtifactRef
from app.models.rtl_bundle import RTLBundle
from app.tools.eda.evidence import EDAStatus, ReportLine


class SynthesisTarget(StrEnum):
    """综合目标：ASIC 需要 Liberty 库，FPGA 需要器件约束。"""

    ASIC = "asic"
    FPGA = "fpga"


class SynthesisRequest(BaseModel):
    """综合请求：RTL + 目标 + 约束。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    bundle: RTLBundle
    top_module: str
    target: SynthesisTarget
    # ASIC 专用
    liberty: ArtifactRef | None = None
    # FPGA 专用
    part_number: str | None = None
    constraints: ArtifactRef | None = None
    # 通用
    parameters: dict[str, int] = Field(default_factory=dict)
    verification_package: str = "legacy"


class SynthesisReport(BaseModel):
    """综合报告：只读工具产出，signoff 恒为 False。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    status: EDAStatus
    run_id: str
    top: str
    tool: str  # "yosys" | "dc" | "genus" | "vivado"
    target: SynthesisTarget
    isolation: str
    reason: str = ""
    # ASIC 结果
    cells: int | None = Field(default=None, ge=0)
    cell_types: dict[str, int] = Field(default_factory=dict)
    area: float | None = Field(default=None, ge=0)
    area_unit: str | None = None
    liberty: ArtifactRef | None = None
    # FPGA 结果
    lut_usage: float | None = Field(default=None, ge=0, le=1)
    ff_usage: float | None = Field(default=None, ge=0, le=1)
    bram_usage: float | None = Field(default=None, ge=0, le=1)
    part_number: str | None = None
    # 溯源
    evidence: dict[str, ReportLine] = Field(default_factory=dict)
    artifacts: dict[str, ArtifactRef] = Field(default_factory=dict)
    bundle_digest: str | None = None
    verification_package: str = "legacy"
    parameters: dict[str, int] | None = None


@runtime_checkable
class SynthesisAdapter(Protocol):
    """综合适配器协议：本地与远程适配器均实现此接口。"""

    tool: str
    target: SynthesisTarget

    def probe(self, *, refresh: bool = False) -> object:
        """探测工具可用性。"""
        ...

    def describe(self) -> str:
        """一句话描述。"""
        ...

    def synthesize(
        self,
        request: SynthesisRequest,
        *,
        store: object,
        executor: object,
    ) -> SynthesisReport:
        """执行综合，返回报告。"""
        ...
