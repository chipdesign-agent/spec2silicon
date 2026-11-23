"""Canvas 双视图、节点锚点与局部改进的结构化模型（F 批）。

边界：

* 结构视图只投影**已校验** Specification 的端口/方向/位宽与时钟复位声明；
  子模块、域与连线只能来自已批准 parser 的 ``ToolTopology``，本模块不从
  信号名推断拓扑，也不把声明当成连通性；
* 轨迹视图按 ``run -> attempt -> stage`` 投影，``execution_status`` 只由阶段
  结论映射；``modified`` 是独立标签，不能把旧 failed 改写成 passed；
* ``NodeAnchor`` 的每个文件、诊断位置与证据都必须能在同一次 run 的工程清单与
  阶段报告里对上 checksum，客户端不能自带断言来源；
* 模型只描述身份与结论，不携带源码正文、日志正文或波形。
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.artifacts import ArtifactRef, normalize_checksum
from app.models.enums import ArtifactKind
from app.models.results import SourceLocation
from app.models.rtl_bundle import logical_path

#: 局部指令下限（去空白后）：过短文本无法描述要修改的行为。
MIN_INSTRUCTION_CHARS = 12
#: 局部指令上限（计划 F 批：输入指令最多 8 KiB）。
MAX_INSTRUCTION_BYTES = 8 * 1024
#: 单次提案允许修改的文件数。
MAX_PATCH_FILES = 8
#: 单个文件 Diff 上限。
MAX_DIFF_CHARS = 64 * 1024
#: 一份提案的 Diff 总量上限。
MAX_PATCH_BYTES = 256 * 1024

#: 节点 id 形如 ``visible.1`` / ``design.0``；attempt 0 表示尚未执行。
NODE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\.[0-9]{1,2}$")
GRAPH_REVISION_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
DIGEST_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
PROPOSAL_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
STAGE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

STAGE_ORDER: tuple[str, ...] = (
    "spec", "design", "lint", "visible", "debug", "hidden",
    "coverage", "mutation", "formal", "synth", "schematic", "backend",
)
EDA_STAGES: tuple[str, ...] = (
    "coverage", "mutation", "formal", "synth", "schematic", "backend",
)

#: v2 阶段结论的合法取值；与服务端 ``StageStatus`` 一致。
KNOWN_STAGE_STATUSES: frozenset[str] = frozenset({
    "PENDING", "RUNNING", "PASSED", "FAILED", "BLOCKED", "NOT_INSTALLED",
    "LICENSE_UNAVAILABLE", "UNSUPPORTED", "ERROR", "TIMEOUT", "INTERRUPTED",
})

#: 工具证据阶段之外的阶段：``debug`` 不产生独立工具证据。
ExecutionStatusName = Literal[
    "idle", "queued", "running", "passed", "failed", "timeout", "blocked",
    "not_installed", "license_unavailable", "unsupported", "error",
    "interrupted", "unknown",
]


class CanvasModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceKind(str, Enum):
    """结构元素的来源：声明、工具提取或未知。"""

    DECLARED = "declared"
    TOOL = "tool"
    UNKNOWN = "unknown"


class StructureStatus(str, Enum):
    """结构视图的可信度。缺 parser 时声明仍可浏览，但拓扑保持 unknown。"""

    DECLARED_ONLY = "declared_only"
    VERIFIED = "verified"
    UNSUPPORTED = "unsupported"


class StructuralNode(CanvasModel):
    node_id: str = Field(min_length=1, max_length=160)
    label: str = Field(min_length=1, max_length=160)
    kind: Literal["design", "port", "instance", "domain"]
    source: SourceKind
    direction: Literal["input", "output", "inout"] | None = None
    width: int | None = Field(default=None, ge=1, le=4096)
    note: str = ""

    @model_validator(mode="after")
    def declared_ports_only(self) -> Self:
        if self.kind == "port" and (self.direction is None or self.width is None):
            raise ValueError("端口节点必须带方向与位宽")
        if self.kind in {"instance", "domain"} and self.source is not SourceKind.TOOL:
            raise ValueError("实例或域只能来自工具提取，不能由声明或猜测产生")
        return self


class StructuralEdge(CanvasModel):
    edge_id: str = Field(min_length=1, max_length=160)
    source_node: str = Field(min_length=1, max_length=160)
    target_node: str = Field(min_length=1, max_length=160)
    label: str = ""
    source: SourceKind = SourceKind.TOOL
    #: 连线本身不提供"可执行动作"；没有来源时只展示。
    executable: Literal[False] = False

    @model_validator(mode="after")
    def tool_only(self) -> Self:
        if self.source is not SourceKind.TOOL:
            raise ValueError("连线只能来自已批准 parser 的提取结果")
        if self.source_node == self.target_node:
            raise ValueError("连线不能指向自身")
        return self


class ToolInstance(CanvasModel):
    instance_id: str = Field(min_length=1, max_length=120)
    module: str = Field(min_length=1, max_length=120)
    note: str = ""


class ToolConnection(CanvasModel):
    connection_id: str = Field(min_length=1, max_length=160)
    source_ref: str = Field(min_length=1, max_length=160)
    target_ref: str = Field(min_length=1, max_length=160)
    signal: str = Field(min_length=1, max_length=120)


class ToolTopology(CanvasModel):
    """已批准 elaboration/netlist parser 的输出；不是 LLM 推断的拓扑。"""

    parser: str = Field(min_length=1, max_length=64)
    parser_version: str = Field(default="", max_length=64)
    design: str = Field(min_length=1, max_length=64)
    instances: tuple[ToolInstance, ...] = Field(default=(), max_length=128)
    connections: tuple[ToolConnection, ...] = Field(default=(), max_length=512)


class CanvasProjection(CanvasModel):
    design: str = Field(min_length=1, max_length=64)
    specification_digest: str | None = None
    structure_status: StructureStatus
    structure_source: SourceKind
    topology_parser: str | None = None
    topology_version: str | None = None
    nodes: tuple[StructuralNode, ...] = ()
    edges: tuple[StructuralEdge, ...] = ()
    clocking: str = ""
    reset_strategy: str = ""
    notes: tuple[str, ...] = ()

    @field_validator("specification_digest")
    @classmethod
    def _digest(cls, value: str | None) -> str | None:
        return None if value is None else normalize_checksum(value)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.structure_status is StructureStatus.VERIFIED:
            if self.topology_parser is None:
                raise ValueError("工具提取的结构必须记录 parser 名称")
            if self.specification_digest is None:
                raise ValueError("工具提取的结构必须绑定已校验 Specification")
            if not any(node.kind == "instance" for node in self.nodes):
                raise ValueError("工具提取的结构必须包含至少一个实例")
        elif self.edges:
            raise ValueError("没有工具提取时不能产生连线")
        ids = [node.node_id for node in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("结构节点 id 重复")
        known = set(ids)
        for edge in self.edges:
            if edge.source_node not in known or edge.target_node not in known:
                raise ValueError("连线端点必须属于已投影节点")
        return self


class ToolBadgeView(CanvasModel):
    """阶段工具徽章：未绑定/已选择/实际执行/回退。

    报告只携带实际执行与产物；没有绑定快照时不得声称 adapter 来源。
    """

    state: Literal["unbound", "selected", "executed", "fallback"] = "unbound"
    adapter: str | None = None
    ecosystem: str | None = None
    note: str = ""

    @model_validator(mode="after")
    def honest(self) -> Self:
        if self.state in {"selected", "fallback"} and self.adapter is None:
            raise ValueError("选中或回退徽章必须记录 adapter 来源")
        return self


class StageSnapshot(CanvasModel):
    """从 v2 WorkflowReport 抽出的单条阶段结论（不含源码与日志正文）。"""

    stage: str = Field(min_length=1, max_length=32)
    status: str = Field(min_length=1, max_length=32)
    attempt: int = Field(ge=0, le=5, strict=True)
    bundle_digest: str | None = None
    rtl_checksum: str | None = None
    reason_code: str | None = Field(default=None, max_length=64)
    artifacts: tuple[ArtifactRef, ...] = Field(default=(), max_length=64)
    source_locations: tuple[SourceLocation, ...] = Field(default=(), max_length=64)
    formal_tasks: tuple[str, ...] = Field(default=(), max_length=12)
    has_eda_evidence: bool = False

    @field_validator("stage")
    @classmethod
    def _stage(cls, value: str) -> str:
        if not STAGE_PATTERN.match(value):
            raise ValueError("stage 非法")
        return value

    @field_validator("status")
    @classmethod
    def _status(cls, value: str) -> str:
        if value not in KNOWN_STAGE_STATUSES:
            raise ValueError(f"未知阶段状态: {value}")
        return value

    @field_validator("bundle_digest", "rtl_checksum")
    @classmethod
    def _optional_digest(cls, value: str | None) -> str | None:
        return None if value is None else normalize_checksum(value)

    @model_validator(mode="after")
    def evidence_identity(self) -> Self:
        for location in self.source_locations:
            if location.evidence not in self.artifacts:
                raise ValueError("诊断位置必须引用本阶段已归档的证据")
            if self.bundle_digest is not None and location.bundle_digest != self.bundle_digest:
                raise ValueError("诊断位置属于其他 RTL 工程")
        if self.stage in {"visible", "hidden"} and self.has_eda_evidence:
            raise ValueError("仿真阶段不能携带 EDA 工具证据")
        return self


class BundleFileView(CanvasModel):
    path: str = Field(min_length=1, max_length=240)
    role: Literal["source", "header"] = "source"
    artifact: ArtifactRef

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return logical_path(value)

    @model_validator(mode="after")
    def rtl_only(self) -> Self:
        if self.artifact.kind is not ArtifactKind.RTL:
            raise ValueError("工程清单文件必须引用 RTL Artifact")
        return self


class RunSnapshot(CanvasModel):
    """Canvas 的唯一输入：由服务端从已归档报告重建，客户端不能自带。"""

    run_id: str = Field(min_length=1, max_length=128)
    design: str = Field(min_length=1, max_length=64)
    specification_digest: str | None = None
    entry_file: str | None = Field(default=None, max_length=240)
    bundle_digest: str | None = None
    rtl_checksum: str | None = None
    bundle_files: tuple[BundleFileView, ...] = Field(default=(), max_length=32)
    required_stages: tuple[str, ...] = ()
    enabled_eda_stages: tuple[str, ...] = ()
    stages: tuple[StageSnapshot, ...] = Field(default=(), max_length=72)
    dependency_manifest: ArtifactRef | None = None
    options_digest: str | None = None
    isolation: str = Field(default="unknown", max_length=16)
    resumed_from_run_id: str | None = Field(default=None, max_length=128)

    @field_validator("specification_digest")
    @classmethod
    def _spec_digest(cls, value: str | None) -> str | None:
        return None if value is None else normalize_checksum(value)

    @field_validator("bundle_digest", "rtl_checksum")
    @classmethod
    def _optional_digest(cls, value: str | None) -> str | None:
        return None if value is None else normalize_checksum(value)

    @field_validator("entry_file")
    @classmethod
    def _entry(cls, value: str | None) -> str | None:
        return None if value is None else logical_path(value)

    @field_validator("required_stages", "enabled_eda_stages")
    @classmethod
    def _stages(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for stage in value:
            if not STAGE_PATTERN.match(stage):
                raise ValueError(f"阶段名非法: {stage}")
        if len(value) != len(set(value)):
            raise ValueError("阶段名重复")
        return value

    @model_validator(mode="after")
    def coherent(self) -> Self:
        keys = [(item.stage, item.attempt) for item in self.stages]
        if len(keys) != len(set(keys)):
            raise ValueError("阶段与轮次重复")
        paths = [item.path for item in self.bundle_files]
        if len(paths) != len({path.casefold() for path in paths}):
            raise ValueError("工程文件路径重复或大小写碰撞")
        if self.entry_file is not None and paths and self.entry_file not in paths:
            raise ValueError("entry_file 必须属于工程清单")
        if self.bundle_files and self.bundle_digest is None:
            raise ValueError("完整工程清单必须绑定 bundle_digest")
        if not set(self.enabled_eda_stages) <= set(EDA_STAGES):
            raise ValueError("工具证据阶段超出登记范围")
        return self


class AnchorFile(CanvasModel):
    path: str = Field(min_length=1, max_length=240)
    role: Literal["source", "header"] = "source"
    artifact: ArtifactRef
    checksum: str
    version: int = Field(ge=1)

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return logical_path(value)

    @field_validator("checksum")
    @classmethod
    def _checksum(cls, value: str) -> str:
        return normalize_checksum(value)

    @model_validator(mode="after")
    def identity(self) -> Self:
        if self.artifact.kind is not ArtifactKind.RTL:
            raise ValueError("锚点文件必须引用 RTL Artifact")
        if self.checksum != self.artifact.checksum:
            raise ValueError("锚点 checksum 与 Artifact 不一致")
        if self.version != self.artifact.version:
            raise ValueError("锚点版本与 Artifact 不一致")
        return self


class NodeAnchor(CanvasModel):
    """服务端重建的节点锚点；客户端只能提交 node_id 与身份摘要。"""

    anchor_id: str = Field(min_length=1, max_length=96)
    tenant: str = Field(min_length=1, max_length=24)
    project: str | None = Field(default=None, max_length=24)
    workspace: str | None = Field(default=None, max_length=24)
    owner: str | None = Field(default=None, max_length=128)
    design_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=128)
    node_id: str = Field(min_length=1, max_length=96)
    stage: str = Field(min_length=1, max_length=32)
    attempt: int = Field(ge=0, le=5, strict=True)
    graph_revision: str
    bundle_digest: str | None = None
    rtl_checksum: str | None = None
    files: tuple[AnchorFile, ...] = ()
    source_locations: tuple[SourceLocation, ...] = ()
    logs: tuple[ArtifactRef, ...] = ()
    evidence: tuple[ArtifactRef, ...] = ()
    signals: tuple[str, ...] = ()
    assertions: tuple[str, ...] = ()
    signal_source: Literal["none", "tool_topology"] = "none"
    assertion_source: Literal["none", "formal_task"] = "none"
    execution_status: ExecutionStatusName = "unknown"
    executable: bool = False
    reason: str = ""

    @field_validator("node_id")
    @classmethod
    def _node_id(cls, value: str) -> str:
        if not NODE_ID_PATTERN.match(value):
            raise ValueError("node_id 必须是 <stage>.<attempt>")
        return value

    @field_validator("graph_revision")
    @classmethod
    def _revision(cls, value: str) -> str:
        if not GRAPH_REVISION_PATTERN.match(value):
            raise ValueError("graph_revision 必须是 sha256 摘要")
        return value

    @field_validator("bundle_digest", "rtl_checksum")
    @classmethod
    def _optional_digest(cls, value: str | None) -> str | None:
        return None if value is None else normalize_checksum(value)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if "." not in self.node_id or self.node_id != f"{self.stage}.{self.attempt}":
            raise ValueError("node_id 必须与 stage/attempt 一致")
        if self.executable and not self.files:
            raise ValueError("可执行锚点必须带文件身份")
        if self.stage == "spec" and self.executable:
            raise ValueError("规格阶段不提供 RTL 局部动作")
        for location in self.source_locations:
            if location.evidence not in self.evidence:
                raise ValueError("诊断位置证据必须属于锚点")
            if self.bundle_digest is not None and location.bundle_digest != self.bundle_digest:
                raise ValueError("诊断位置属于其他工程")
        for name in self.signals:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", name):
                raise ValueError("信号名非法")
        if self.signals and self.signal_source == "none":
            raise ValueError("信号必须有明确来源")
        if self.assertions and self.assertion_source == "none":
            raise ValueError("断言必须有明确来源")
        return self


class StageNodeView(CanvasModel):
    node_id: str
    stage: str
    attempt: int
    execution_status: ExecutionStatusName
    modified: bool = False
    graph_revision: str
    bundle_digest: str | None = None
    rtl_checksum: str | None = None
    reason_code: str | None = None
    artifacts: tuple[ArtifactRef, ...] = ()
    evidence: tuple[ArtifactRef, ...] = ()
    source_locations: tuple[SourceLocation, ...] = ()
    tool: ToolBadgeView = Field(default_factory=ToolBadgeView)
    note: str = ""


class TrajectoryEdge(CanvasModel):
    edge_id: str
    source_node: str
    target_node: str
    kind: Literal["retry", "repair", "resume"]


class CanvasView(CanvasModel):
    run_id: str
    design: str
    graph_revision: str
    bundle_digest: str | None = None
    rtl_checksum: str | None = None
    specification_digest: str | None = None
    #: 本次 run 的完整工程文件身份；供跨文件 patch 组合与展示，不含源码正文。
    files: tuple[BundleFileView, ...] = ()
    structure: CanvasProjection
    trajectory: tuple[StageNodeView, ...] = ()
    edges: tuple[TrajectoryEdge, ...] = ()
    anchors: tuple[NodeAnchor, ...] = ()
    notes: tuple[str, ...] = ()


class PatchChange(CanvasModel):
    path: str = Field(min_length=1, max_length=240)
    base_version: int = Field(ge=1)
    base_checksum: str
    diff: str = Field(min_length=8, max_length=MAX_DIFF_CHARS)

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return logical_path(value)

    @field_validator("base_checksum")
    @classmethod
    def _checksum(cls, value: str) -> str:
        return normalize_checksum(value)

    @model_validator(mode="after")
    def unified_diff(self) -> Self:
        if "\x00" in self.diff or "\r" in self.diff:
            raise ValueError("Diff 必须是文本且只使用换行符")
        if not self.diff.lstrip().startswith("--- ") or "\n+++ " not in self.diff:
            raise ValueError("Diff 必须是统一格式（--- / +++）")
        if "@@" not in self.diff:
            raise ValueError("Diff 缺少 hunk 头")
        return self


class PatchProposal(CanvasModel):
    proposal_id: str
    base_run_id: str
    anchor_id: str
    node_id: str
    stage: str
    attempt: int
    graph_revision: str
    bundle_digest: str | None = None
    instruction: str
    instruction_checksum: str
    changes: tuple[PatchChange, ...] = ()
    cross_file: bool = False
    cross_file_paths: tuple[str, ...] = ()
    approval_required: Literal[True] = True
    executable: bool = True
    checksum: str
    notes: tuple[str, ...] = ()

    @field_validator("proposal_id")
    @classmethod
    def _proposal_id(cls, value: str) -> str:
        if not PROPOSAL_ID_PATTERN.match(value):
            raise ValueError("proposal_id 必须是 32 位十六进制")
        return value

    @field_validator("graph_revision")
    @classmethod
    def _revision(cls, value: str) -> str:
        if not GRAPH_REVISION_PATTERN.match(value):
            raise ValueError("graph_revision 必须是 sha256 摘要")
        return value

    @field_validator("checksum", "instruction_checksum")
    @classmethod
    def _checksum(cls, value: str) -> str:
        return normalize_checksum(value)

    @field_validator("bundle_digest")
    @classmethod
    def _optional_digest(cls, value: str | None) -> str | None:
        return None if value is None else normalize_checksum(value)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if not self.changes:
            raise ValueError("提案至少包含一个文件变更")
        paths = [change.path for change in self.changes]
        if len(paths) != len(set(paths)):
            raise ValueError("同一文件不能重复变更")
        if self.cross_file and not self.cross_file_paths:
            raise ValueError("跨文件提案必须列明扩展文件")
        if not self.cross_file and self.cross_file_paths:
            raise ValueError("未确认跨文件时不能携带扩展文件")
        if not set(self.cross_file_paths) <= set(paths):
            raise ValueError("跨文件清单必须属于本次变更")
        return self


class RerunPlan(CanvasModel):
    """节点到既有入口的映射结果；不支持任意内部节点跳转。"""

    mode: Literal["new_run", "resume"]
    entry: Literal["spec", "design", "verify", "eda"]
    source_node: str | None = None
    required_stages: tuple[str, ...] = ()
    reused_stages: tuple[str, ...] = ()
    invalidated_stages: tuple[str, ...] = ()
    evidence_reused: tuple[ArtifactRef, ...] = ()
    requires_confirmation: bool = True
    reason: str = ""
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.mode == "new_run" and self.entry not in {"spec", "design"}:
            raise ValueError("新 run 只能从 spec 或旧 bundle（design）入口开始")
        if self.mode == "resume" and self.entry == "spec":
            raise ValueError("resume 必须复用既有规格，不能从 spec 入口重跑")
        if self.entry == "eda" and not self.required_stages:
            raise ValueError("eda 入口必须显式要求工具证据阶段")
        if len(self.required_stages) != len(set(self.required_stages)):
            raise ValueError("required_stages 重复")
        return self


class ReproductionManifest(CanvasModel):
    """复现档案：父 run、patch、入口、资源与证据指纹；不含源码正文。"""

    schema_version: Literal[1] = 1
    base_run_id: str
    design: str
    specification_digest: str | None = None
    base_bundle_digest: str | None = None
    base_rtl_checksum: str | None = None
    proposal_id: str | None = None
    proposal_checksum: str | None = None
    entry: str
    required_stages: tuple[str, ...] = ()
    reused_evidence: tuple[ArtifactRef, ...] = ()
    options_digest: str | None = None
    isolation: str = "unknown"
    tool_changes: bool = False
    resource_changes: bool = False
    checksum: str

    @field_validator(
        "specification_digest", "base_bundle_digest", "base_rtl_checksum",
        "proposal_checksum", "options_digest", "checksum",
    )
    @classmethod
    def _digest(cls, value: str | None) -> str | None:
        return None if value is None else normalize_checksum(value)


__all__ = [
    "DIGEST_PATTERN",
    "EDA_STAGES",
    "GRAPH_REVISION_PATTERN",
    "KNOWN_STAGE_STATUSES",
    "MAX_DIFF_CHARS",
    "MAX_INSTRUCTION_BYTES",
    "MAX_PATCH_BYTES",
    "MAX_PATCH_FILES",
    "MIN_INSTRUCTION_CHARS",
    "NODE_ID_PATTERN",
    "PROPOSAL_ID_PATTERN",
    "STAGE_ORDER",
    "AnchorFile",
    "BundleFileView",
    "CanvasModel",
    "CanvasProjection",
    "CanvasView",
    "ExecutionStatusName",
    "NodeAnchor",
    "PatchChange",
    "PatchProposal",
    "ReproductionManifest",
    "RerunPlan",
    "RunSnapshot",
    "SourceKind",
    "StageNodeView",
    "StageSnapshot",
    "StructureStatus",
    "StructuralEdge",
    "StructuralNode",
    "ToolBadgeView",
    "ToolConnection",
    "ToolInstance",
    "ToolTopology",
    "TrajectoryEdge",
    "logical_path",
]
