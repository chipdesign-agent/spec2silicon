"""Implementation Flow 定义：多阶段编排、依赖与状态管理。

Flow 定义一组有序 Stage，每个 Stage 绑定工具能力、输入约束和产物期望。
Flow 不执行工具——它只描述「做什么、按什么顺序、依赖什么」。

设计原则：
- Flow 是不可变的声明式定义（frozen Pydantic model）
- Stage 之间的依赖通过 Port 接线，与 Workflow 模型一致
- 每个 Stage 可绑定一个 Capability 查询（stage + target → tool 候选）
- Flow 不硬编码工具选择：同一个 Stage 可以用不同工具执行
- BLOCKED 与 FAILED 严格区分
"""
from __future__ import annotations

from collections import defaultdict
from enum import StrEnum
from heapq import heapify, heappop, heappush
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.tools.eda.capability import EDATarget, ToolCategory
from app.workflow.unified.models import StageKind


class FlowDomain(StrEnum):
    """Flow 所属的实现域。"""

    FPGA = "fpga"
    ASIC = "asic"


class FlowStageState(StrEnum):
    """Flow Stage 的执行状态（与 StageState 对齐，增加 NOT_APPLICABLE）。"""

    PENDING = "PENDING"
    READY = "READY"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class FlowPort(BaseModel):
    """Flow Stage 的输入/输出端口。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    artifact_type: str
    required: bool = True


class FlowStageEdge(BaseModel):
    """Stage 之间的数据依赖。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    upstream: str
    downstream: str
    output_port: str
    input_port: str


class FlowStage(BaseModel):
    """Flow 中的一个阶段。

    每个 Stage 声明：
    - 它属于哪个 StageKind（用于查找可用工具）
    - 它的输入/输出端口
    - 它的工具候选条件（category + target）
    - 它是否必须执行
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    stage_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    kind: StageKind
    inputs: tuple[FlowPort, ...] = ()
    outputs: tuple[FlowPort, ...] = ()
    #: 工具选择条件：Flow 用 category + target 查找候选工具
    tool_category: ToolCategory | None = None
    tool_target: EDATarget | None = None
    required: bool = True
    max_attempts: int = Field(default=1, ge=1, le=8)
    description: str = ""

    @model_validator(mode="after")
    def unique_port_names(self) -> Self:
        input_names = {p.name for p in self.inputs}
        output_names = {p.name for p in self.outputs}
        if len(input_names) != len(self.inputs):
            raise ValueError("输入端口名称重复")
        if len(output_names) != len(self.outputs):
            raise ValueError("输出端口名称重复")
        return self


class ImplementationFlow(BaseModel):
    """一个完整的实现流程定义（FPGA 或 ASIC）。

    Flow 是不可变声明：定义 Stage 集合、依赖关系和工具选择条件。
    不绑定具体工具实例——那是调度器的职责。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    flow_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    display_name: str = Field(min_length=1, max_length=120)
    domain: FlowDomain
    version: int = Field(default=1, ge=1, le=2**31 - 1)
    stages: tuple[FlowStage, ...] = Field(min_length=1, max_length=64)
    edges: tuple[FlowStageEdge, ...] = ()
    description: str = ""

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        stage_ids = {s.stage_id for s in self.stages}
        if len(stage_ids) != len(self.stages):
            raise ValueError("Stage ID 重复")
        # 检查边的端点存在
        for edge in self.edges:
            if edge.upstream not in stage_ids:
                raise ValueError(f"边的上游不存在: {edge.upstream}")
            if edge.downstream not in stage_ids:
                raise ValueError(f"边的下游不存在: {edge.downstream}")
        # 检查输入端口被覆盖
        wired: set[tuple[str, str]] = set()
        stage_map = {s.stage_id: s for s in self.stages}
        input_ports: dict[tuple[str, str], str] = {}
        for stage in self.stages:
            for port in stage.inputs:
                input_ports[(stage.stage_id, port.name)] = port.artifact_type
        for edge in self.edges:
            key = (edge.downstream, edge.input_port)
            if key in wired:
                raise ValueError(f"输入端口被多次接线: {key}")
            if key not in input_ports:
                raise ValueError(f"输入端口不存在: {key}")
            upstream = stage_map[edge.upstream]
            output_types = {p.name: p.artifact_type for p in upstream.outputs}
            if edge.output_port not in output_types:
                raise ValueError(
                    f"上游 {edge.upstream} 没有输出端口 {edge.output_port}"
                )
            if output_types[edge.output_port] != input_ports[key]:
                raise ValueError(
                    f"端口类型不匹配: {edge.output_port} → {edge.input_port}"
                )
            wired.add(key)
        # 所有必需输入必须被接线
        for stage in self.stages:
            for port in stage.inputs:
                if port.required and (stage.stage_id, port.name) not in wired:
                    raise ValueError(
                        f"必需输入端口未接线: {stage.stage_id}.{port.name}"
                    )
        # 无环检查
        self.topological_order()
        return self

    def topological_order(self) -> tuple[str, ...]:
        """返回拓扑排序的 stage_id 序列。"""
        counts: dict[str, int] = {s.stage_id: 0 for s in self.stages}
        downstream: dict[str, list[str]] = defaultdict(list)
        for edge in self.edges:
            counts[edge.downstream] += 1
            downstream[edge.upstream].append(edge.downstream)
        ready = [k for k, v in counts.items() if v == 0]
        heapify(ready)
        ordered: list[str] = []
        while ready:
            node = heappop(ready)
            ordered.append(node)
            for child in downstream[node]:
                counts[child] -= 1
                if counts[child] == 0:
                    heappush(ready, child)
        if len(ordered) != len(counts):
            raise ValueError("Flow 存在循环依赖")
        return tuple(ordered)

    def get_stage(self, stage_id: str) -> FlowStage:
        for stage in self.stages:
            if stage.stage_id == stage_id:
                return stage
        raise KeyError(f"Stage 不存在: {stage_id}")

    def upstream_of(self, stage_id: str) -> list[str]:
        return [
            e.upstream for e in self.edges if e.downstream == stage_id
        ]

    def downstream_of(self, stage_id: str) -> list[str]:
        return [
            e.downstream for e in self.edges if e.upstream == stage_id
        ]
