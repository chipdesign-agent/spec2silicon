"""固定版本的工作流与以 Revision 为输入的逻辑运行。"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from enum import StrEnum
from heapq import heapify, heappop, heappush
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import RunConfigOverrides, ToolchainProfile
from app.models.rtl_bundle import text_bundle_digest
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
StableId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Checksum = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
VerilogName = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_$]{0,127}$")]
MANAGED_IMAGE_ID_KEY = "managed_image_id"


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class StageKind(StrEnum):
    LINT = "lint"
    SIMULATION = "simulation"
    FORMAL = "formal"
    SYNTHESIS = "synthesis"
    NETLIST = "netlist"
    COVERAGE = "coverage"
    MUTATION = "mutation"
    SCHEMATIC = "schematic"
    DEMO_BACKEND = "demo_backend"
    PPA = "ppa"
    OPENROAD = "openroad"
    # Phase G: Implementation Flow 阶段
    STA = "sta"
    FLOORPLAN = "floorplan"
    PLACEMENT = "placement"
    CTS = "cts"
    ROUTING = "routing"
    BITSTREAM = "bitstream"
    DRC = "drc"
    LVS = "lvs"


class RunState(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    CANCELING = "CANCELING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    TIMEOUT = "TIMEOUT"
    CANCELED = "CANCELED"


class StageState(StrEnum):
    WAITING = "WAITING"
    READY = "READY"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    CANCELING = "CANCELING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    TIMEOUT = "TIMEOUT"
    CANCELED = "CANCELED"
    SKIPPED_DEPENDENCY = "SKIPPED_DEPENDENCY"


class Port(Contract):
    name: Name
    artifact_type: Name


class StageSpec(Contract):
    stage_id: Name
    kind: StageKind
    inputs: tuple[Port, ...] = Field(default=(), max_length=32)
    outputs: tuple[Port, ...] = Field(default=(), max_length=32)
    required_for_run: bool = True
    max_attempts: int = Field(default=1, ge=1, le=8)

    @model_validator(mode="after")
    def unique_ports(self) -> Self:
        if any(len({port.name for port in ports}) != len(ports) for ports in (self.inputs, self.outputs)):
            raise ValueError("阶段输入或输出名称重复")
        return self


class StageEdge(Contract):
    upstream_id: Name
    downstream_id: Name
    output_name: Name
    input_name: Name
    required: bool = True


class Workflow(Contract):
    workflow_id: Name
    version: int = Field(ge=1, le=2**31 - 1)
    stages: tuple[StageSpec, ...] = Field(min_length=1, max_length=64)
    edges: tuple[StageEdge, ...] = Field(default=(), max_length=512)

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        stages = {stage.stage_id: stage for stage in self.stages}
        if len(stages) != len(self.stages) or not any(stage.required_for_run for stage in self.stages):
            raise ValueError("阶段 ID 重复或没有必需阶段")
        inputs = {(s.stage_id, p.name): p.artifact_type for s in self.stages for p in s.inputs}
        outputs = {(s.stage_id, p.name): p.artifact_type for s in self.stages for p in s.outputs}
        wired: set[tuple[str, str]] = set()
        for edge in self.edges:
            source, destination = (edge.upstream_id, edge.output_name), (edge.downstream_id, edge.input_name)
            if destination in wired or destination not in inputs or outputs.get(source) != inputs[destination]:
                raise ValueError("依赖端口不存在、类型不符或已接线")
            wired.add(destination)
        if wired != inputs.keys():
            raise ValueError("声明的输入端口缺少依赖")
        self.stage_order()
        return self

    def stage_order(self) -> tuple[str, ...]:
        counts = dict.fromkeys((stage.stage_id for stage in self.stages), 0)
        downstream: dict[str, list[str]] = defaultdict(list)
        for edge in self.edges:
            counts[edge.downstream_id] += 1
            downstream[edge.upstream_id].append(edge.downstream_id)
        ready = [key for key, count in counts.items() if count == 0]
        heapify(ready)
        ordered: list[str] = []
        while ready:
            stage = heappop(ready)
            ordered.append(stage)
            for successor in downstream[stage]:
                counts[successor] -= 1
                if counts[successor] == 0:
                    heappush(ready, successor)
        if len(ordered) != len(counts):
            raise ValueError("工作流存在循环依赖")
        return tuple(ordered)

    def definition(self) -> dict[str, object]:
        model = self.model_dump(mode="json")
        model["edges"].sort(key=lambda edge: (edge["downstream_id"], edge["input_name"]))
        model["stages"].sort(key=lambda stage: stage["stage_id"])
        for stage in model["stages"]:
            for ports in (stage["inputs"], stage["outputs"]):
                ports.sort(key=lambda port: port["name"])
        return model

    @property
    def checksum(self) -> str:
        return text_bundle_digest(self.definition())


class LaunchSpec(Contract):
    """上层授权和 Runtime 注册表审批后的输入；不直接作为 HTTP 请求模型。"""

    runtime_profile: Name
    runtime_profile_version: int = Field(ge=1, le=2**31 - 1)
    approved_toolchain: ToolchainProfile
    requested_resources: ResourceRequest
    approved_resources: ResourceRequest
    overrides: RunConfigOverrides = Field(default_factory=RunConfigOverrides)
    top_module: VerilogName | None = None

    @model_validator(mode="after")
    def validate_approval(self) -> Self:
        if self.approved_toolchain.observed or self.overrides.llm_mode is not None:
            raise ValueError("验证 Run 不接受实测工具链声明或生成模式")
        if self.overrides.toolchain is not None and self.overrides.toolchain != self.approved_toolchain:
            raise ValueError("运行覆盖与批准工具链不匹配")
        if self.overrides.execution_target not in (None, self.approved_toolchain.execution_target):
            raise ValueError("运行目标与批准工具链不匹配")
        requested = self.requested_resources.as_tuple()
        approved = self.approved_resources.as_tuple()
        if any(a > r for a, r in zip(approved, requested, strict=True)):
            raise ValueError("批准资源不得超过请求资源")
        return self

    def binding_overrides(self) -> RunConfigOverrides:
        return self.overrides.model_copy(update={
            "toolchain": self.approved_toolchain,
            "execution_target": self.approved_toolchain.execution_target,
        })


class LogicalRun(Contract):
    run_id: StableId
    scope: ResourceScope
    design_id: StableId
    design_revision_id: StableId
    snapshot_hash: Checksum
    binding_checksum: Checksum
    workflow_id: Name
    workflow_version: int
    workflow_sha256: Checksum
    spec: LaunchSpec
    actor: str
    state: RunState
    generation: int
    created_at: datetime
    finished_at: datetime | None = None
    cancel_requested_at: datetime | None = None
    manifest: ArtifactRef | None = None
    verification_task_id: StableId | None = None
    verification_plan_version_id: StableId | None = None
    verification_plan_version: int | None = Field(default=None, ge=1, le=2**31 - 1)
    verification_plan_checksum: Checksum | None = None

    @model_validator(mode="after")
    def complete_verification_context(self) -> Self:
        values = (
            self.verification_task_id,
            self.verification_plan_version_id,
            self.verification_plan_version,
            self.verification_plan_checksum,
        )
        if any(value is None for value in values) and not all(value is None for value in values):
            raise ValueError("Verification Task/Plan 关联必须四字段同时提供或同时为空")
        return self


class Stage(Contract):
    stage_id: Name
    position: int = Field(ge=0)
    kind: StageKind
    state: StageState
    reason: str | None = None
    job_id: StableId | None = None
