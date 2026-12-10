"""EDA 工具能力注册表（Capability Registry）。

职责：
- 描述每个 EDA 工具的实际能力（阶段、目标、输入、产物、约束）
- 区分「理论支持」「当前安装版本支持」「当前环境可执行」「当前 License 授权」
- 复用现有 Probe、Profile、Provider 基础设施，不重复造轮子

四层事实（固定）：
1. declared  — 工具理论上声明支持的能力（来自产品目录）
2. probed    — 当前安装版本实际探测到的能力（来自 probe()）
3. runnable  — 当前环境可执行的能力（probed + 白名单 + 隔离满足）
4. licensed  — 当前 License 授权的能力（runnable + 许可环境变量已配置）

只有 licensed 层的能力才能被 Flow 调度器实际使用。
"""
from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.workflow.unified.models import StageKind


class EDATarget(StrEnum):
    """工具支持的实现目标。"""

    ASIC = "asic"
    FPGA = "fpga"
    BOTH = "both"


class ToolCategory(StrEnum):
    """工具类别。"""

    SYNTHESIS = "synthesis"
    PLACE_AND_ROUTE = "place_and_route"
    STATIC_TIMING = "static_timing"
    FORMAL = "formal"
    SIMULATION = "simulation"
    PHYSICAL_VERIFICATION = "physical_verification"
    BITSTREAM = "bitstream"
    LINT = "lint"
    COVERAGE = "coverage"


class InputRequirement(BaseModel):
    """一种输入需求描述。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    required: bool = True
    description: str = ""
    #: 接受的文件扩展名（如 ".lib", ".v", ".sdc"）
    extensions: tuple[str, ...] = ()


class ArtifactProduction(BaseModel):
    """一种产物描述。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    description: str = ""
    extensions: tuple[str, ...] = ()


class ToolCapability(BaseModel):
    """一个工具在某个 Stage 上的能力声明。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    stage: StageKind
    targets: tuple[EDATarget, ...]
    inputs: tuple[InputRequirement, ...] = ()
    outputs: tuple[ArtifactProduction, ...] = ()
    constraints: tuple[InputRequirement, ...] = ()


class ToolRegistration(BaseModel):
    """一个 EDA 工具的完整能力注册。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tool: str
    vendor: str
    display_name: str
    category: ToolCategory
    is_open_source: bool
    capabilities: tuple[ToolCapability, ...]
    #: 许可证环境变量名（可为空，表示无需许可）
    license_env_vars: tuple[str, ...] = ()
    #: 已知的可执行文件名
    binaries: tuple[str, ...] = ()
    #: 最低版本要求（可选）
    minimum_version: str | None = None
    #: 备注
    notes: str = ""

    @property
    def supported_stages(self) -> tuple[StageKind, ...]:
        return tuple(cap.stage for cap in self.capabilities)

    @property
    def supported_targets(self) -> tuple[EDATarget, ...]:
        targets: set[EDATarget] = set()
        for cap in self.capabilities:
            targets.update(cap.targets)
        return tuple(sorted(targets))


class CapabilityStatus(StrEnum):
    """能力可用性状态。"""

    AVAILABLE = "available"
    NOT_INSTALLED = "not_installed"
    LICENSE_UNAVAILABLE = "license_unavailable"
    UNSUPPORTED = "unsupported"
    NOT_DECLARED = "not_declared"


class CapabilityAssessment(BaseModel):
    """一个工具在特定能力上的可用性评估。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tool: str
    stage: StageKind
    status: CapabilityStatus
    declared: bool = False
    probed: bool = False
    runnable: bool = False
    licensed: bool = False
    detail: str = ""


class CapabilityRegistry:
    """EDA 工具能力注册表。

    单例模式：通过 get_registry() 获取全局实例。
    """

    def __init__(self) -> None:
        self._tools: dict[str, ToolRegistration] = {}

    def register(self, tool: ToolRegistration) -> None:
        """注册一个工具。重复注册同一 tool 会覆盖。"""
        self._tools[tool.tool] = tool

    def get(self, tool: str) -> ToolRegistration | None:
        return self._tools.get(tool)

    def list_tools(self) -> list[ToolRegistration]:
        return list(self._tools.values())

    def list_by_category(self, category: ToolCategory) -> list[ToolRegistration]:
        return [t for t in self._tools.values() if t.category == category]

    def list_by_stage(self, stage: StageKind) -> list[ToolRegistration]:
        return [
            t for t in self._tools.values()
            if any(cap.stage == stage for cap in t.capabilities)
        ]

    def list_by_target(self, target: EDATarget) -> list[ToolRegistration]:
        return [
            t for t in self._tools.values()
            if any(
                target in cap.targets or EDATarget.BOTH in cap.targets
                for cap in t.capabilities
            )
        ]

    def find_tools_for_stage_and_target(
        self, stage: StageKind, target: EDATarget
    ) -> list[ToolRegistration]:
        """查找能在指定目标上执行指定阶段的工具。"""
        results = []
        for tool in self._tools.values():
            for cap in tool.capabilities:
                if cap.stage == stage and (
                    target in cap.targets or EDATarget.BOTH in cap.targets
                ):
                    results.append(tool)
                    break
        return results


#: 全局注册表实例。
_registry = CapabilityRegistry()


def get_registry() -> CapabilityRegistry:
    """获取全局 Capability Registry。"""
    return _registry


def reset_registry() -> CapabilityRegistry:
    """重置注册表（仅测试使用）。返回旧实例。"""
    global _registry
    old = _registry
    _registry = CapabilityRegistry()
    return old
