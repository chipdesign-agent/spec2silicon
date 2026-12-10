"""``verification-workflow@1``：Task 侧可编辑工作流图与确定性编译。

与 RTL 结构模型 ``rtl-structure@1`` 完全独立：不同的节点类型、不同的校验规则、
不同的存储表和 API，只共享 scope/Design/Revision 的只读上下文。

设计约束（来自方案 §3.1 与 §3.4）：

* 数据边与控制边分离。数据边按端口类型接线，控制边只表达触发条件
  （``on_success`` / ``on_failure`` / ``on_terminal``）；
* 图禁止成环，环检测覆盖数据边与控制边的并集；
* 客户端只能画图和填有界配置，**不能**指定 argv、镜像、宿主路径或脚本；
  可执行语义由服务端 catalogue 解析；
* 语义摘要（不含布局）与文档摘要（含布局）分开，草稿拖动重排不得污染已发布版本；
* 形式/覆盖率/后端结论不得顶替仿真 PASS：图里没有仿真节点时判为结构错误；
* 构造期只做**形状**校验（能存下来），**图语义**校验留给 ``validate()`` / ``compile()``，
  否则半成品草稿无法保存，用户在画布上连第一条线之前就得先保证图合法。
"""

from __future__ import annotations

import json
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.rtl_bundle import text_bundle_digest
from app.security.scope import ResourceScope
from app.workflow.unified.models import Checksum, StageKind, VerilogName

NodeId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")]
PortName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")]

#: 与统一运行保持一致的安全边界（方案 §7.3：Workflow 继续既有 64 stages/512 edges）。
MAX_NODES = 64
MAX_EDGES = 512
MAX_GRAPH_BYTES = 512 * 1024
MAX_CONFIG_BYTES = 8 * 1024
COMPILER_VERSION = 1
WORKFLOW_SCHEMA_VERSION = 1
#: 领域模型标识；存储里的 ``schema`` 字段沿用整数判别式（与画布草稿一致），这里只做对外命名。
WORKFLOW_MODEL_ID = "verification-workflow@1"
#: 方案 §3.4：默认最多 3 个修复世代。
MAX_REPAIR_GENERATIONS = 3


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class WorkflowNodeKind(StrEnum):
    ANALYSIS = "analysis"
    LINT = "lint"
    SIMULATION = "simulation"
    FORMAL = "formal"
    COVERAGE = "coverage"
    MUTATION = "mutation"
    SYNTHESIS = "synthesis"
    NETLIST = "netlist"
    SCHEMATIC = "schematic"
    DEMO_BACKEND = "demo_backend"
    PPA = "ppa"
    OPENROAD = "openroad"
    AGENT_DEBUG = "agent_debug"
    RTL_PATCH = "rtl_patch"
    REVERIFICATION = "reverification"


class ControlTrigger(StrEnum):
    ON_SUCCESS = "on_success"
    ON_FAILURE = "on_failure"
    ON_TERMINAL = "on_terminal"


class GateMode(StrEnum):
    ALL = "all"
    ANY = "any"


class LintConfig(Contract):
    warnings_as_errors: bool = False


class SimulationConfig(Contract):
    top_module: VerilogName | None = None
    timeout_s: int = Field(default=1800, ge=1, le=86_400, strict=True)
    repeats: int = Field(default=1, ge=1, le=10, strict=True)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1, strict=True)


class FormalConfig(Contract):
    mode: Literal["prove", "bmc"] = "prove"
    depth: int = Field(default=20, ge=1, le=128, strict=True)


class CoverageConfig(Contract):
    threshold: int = Field(default=0, ge=0, le=100, strict=True)


class MutationConfig(Contract):
    limit: int = Field(default=100, ge=1, le=500, strict=True)


class SynthesisConfig(Contract):
    top_module: VerilogName | None = None


class AgentDebugConfig(Contract):
    max_generations: int = Field(default=MAX_REPAIR_GENERATIONS, ge=1, le=MAX_REPAIR_GENERATIONS,
                                 strict=True)
    max_iterations: int = Field(default=8, ge=1, le=24, strict=True)


class EmptyConfig(Contract):
    """无配置节点占位；``extra="forbid"`` 让任何手填键都被拒。"""


@dataclass(frozen=True)
class NodeSpec:
    """服务端 catalogue 条目：端口、依赖、可执行映射与判定能力。

    ``execution_stage`` 为 ``None`` 表示纯编排节点，不调用任何 EDA 工具；
    ``verdict_source`` 表示该节点能产出真实 PASS/FAIL，只有它才允许挂 ``on_failure``；
    ``requires_simulation_evidence`` 表示结论不得脱离仿真证据独立成立。
    """

    kind: WorkflowNodeKind
    display: str
    outputs: tuple[tuple[str, str], ...]
    inputs: tuple[tuple[str, str], ...] = ()
    required_inputs: tuple[str, ...] = ()
    execution_stage: StageKind | None = None
    config_model: type[Contract] = EmptyConfig
    verdict_source: bool = False
    requires_approval: bool = False
    requires_simulation_evidence: bool = False
    consumes_revision: bool = False


def _spec_entry(kind: WorkflowNodeKind, **kwargs: object) -> tuple[WorkflowNodeKind, NodeSpec]:
    return kind, NodeSpec(kind=kind, **kwargs)  # type: ignore[arg-type]


NODE_SPECS: dict[WorkflowNodeKind, NodeSpec] = dict((
    _spec_entry(
        WorkflowNodeKind.ANALYSIS, display="RTL Analysis",
        outputs=(("report", "rtl-analysis"),), consumes_revision=True,
    ),
    _spec_entry(
        WorkflowNodeKind.LINT, display="Lint",
        outputs=(("lint", "verilator-lint"),),
        execution_stage=StageKind.LINT, config_model=LintConfig,
        verdict_source=True, consumes_revision=True,
    ),
    _spec_entry(
        WorkflowNodeKind.SIMULATION, display="Cocotb Simulation",
        outputs=(("results", "cocotb-results"),),
        execution_stage=StageKind.SIMULATION, config_model=SimulationConfig,
        verdict_source=True, consumes_revision=True,
    ),
    _spec_entry(
        WorkflowNodeKind.FORMAL, display="SymbiYosys Formal",
        outputs=(("formal_status", "sby-status"),),
        inputs=(("sim", "cocotb-results"),), required_inputs=("sim",),
        execution_stage=StageKind.FORMAL, config_model=FormalConfig,
        verdict_source=True, requires_simulation_evidence=True, consumes_revision=True,
    ),
    _spec_entry(
        WorkflowNodeKind.COVERAGE, display="Coverage",
        outputs=(("coverage", "coverage-report"),),
        inputs=(("sim", "cocotb-results"),), required_inputs=("sim",),
        execution_stage=StageKind.COVERAGE, config_model=CoverageConfig,
        requires_simulation_evidence=True, consumes_revision=True,
    ),
    _spec_entry(
        WorkflowNodeKind.MUTATION, display="Mutation Testing",
        outputs=(("mutation", "mutation-report"),),
        inputs=(("sim", "cocotb-results"),), required_inputs=("sim",),
        execution_stage=StageKind.MUTATION, config_model=MutationConfig,
        requires_simulation_evidence=True, consumes_revision=True,
    ),
    _spec_entry(
        WorkflowNodeKind.SYNTHESIS, display="Synthesis",
        outputs=(("netlist_json", "yosys-netlist"),),
        execution_stage=StageKind.SYNTHESIS, config_model=SynthesisConfig,
        consumes_revision=True,
    ),
    _spec_entry(
        WorkflowNodeKind.NETLIST, display="Netlist Schematic",
        outputs=(("netlist_svg", "schematic-svg"),),
        inputs=(("netlist", "yosys-netlist"),),
        execution_stage=StageKind.NETLIST, consumes_revision=True,
    ),
    _spec_entry(
        WorkflowNodeKind.SCHEMATIC, display="Schematic View",
        outputs=(("schematic", "schematic-svg"),),
        inputs=(("netlist", "yosys-netlist"),),
        execution_stage=StageKind.SCHEMATIC,
    ),
    _spec_entry(
        WorkflowNodeKind.DEMO_BACKEND, display="OpenROAD Demo Backend",
        outputs=(("backend_report", "openroad-report"),),
        inputs=(("netlist", "yosys-netlist"),),
        execution_stage=StageKind.DEMO_BACKEND,
    ),
    _spec_entry(
        WorkflowNodeKind.PPA, display="PPA Report",
        outputs=(("ppa", "openroad-timing"),),
        inputs=(("backend", "openroad-report"),),
        execution_stage=StageKind.PPA,
    ),
    _spec_entry(
        WorkflowNodeKind.OPENROAD, display="OpenROAD Flow",
        outputs=(("floorplan", "openroad-report"),),
        inputs=(("netlist", "yosys-netlist"),),
        execution_stage=StageKind.OPENROAD,
    ),
    _spec_entry(
        WorkflowNodeKind.AGENT_DEBUG, display="Agent Debug",
        outputs=(("proposal", "patch-proposal"),),
        inputs=(("sim", "cocotb-results"),), required_inputs=("sim",),
        config_model=AgentDebugConfig,
        requires_simulation_evidence=True, consumes_revision=True,
    ),
    _spec_entry(
        WorkflowNodeKind.RTL_PATCH, display="RTL Patch (approval)",
        outputs=(("revision", "rtl-revision"),),
        inputs=(("proposal", "patch-proposal"),), required_inputs=("proposal",),
        requires_approval=True,
    ),
    _spec_entry(
        WorkflowNodeKind.REVERIFICATION, display="Re-verification (child run)",
        outputs=(("results", "cocotb-results"),),
        inputs=(("revision", "rtl-revision"),), required_inputs=("revision",),
        config_model=SimulationConfig, verdict_source=True,
        requires_simulation_evidence=True,
    ),
))

#: 允许作为 ``on_failure`` 控制边源端的节点：只有真实判定才有失败可言。
VERDICT_KINDS = frozenset(spec.kind for spec in NODE_SPECS.values() if spec.verdict_source)


class Position(Contract):
    x: int = Field(ge=-1_000_000, le=1_000_000, strict=True)
    y: int = Field(ge=-1_000_000, le=1_000_000, strict=True)


class WorkflowNode(Contract):
    node_id: NodeId = Field(alias="id")
    kind: WorkflowNodeKind
    label: str = Field(default="", max_length=120)
    gate: GateMode = GateMode.ALL
    config: dict[str, object] = Field(default_factory=dict)
    position: Position | None = None

    @field_validator("config")
    @classmethod
    def _bounded_config(cls, value: dict[str, object]) -> dict[str, object]:
        if len(_canonical(value)) > MAX_CONFIG_BYTES:
            raise ValueError("节点配置超过安全上限")
        return value


class DataEdge(BaseModel):
    """数据边；``from``/``to`` 是画布侧的直观写法，内部保留显式端口字段名。"""

    source: NodeId
    source_port: PortName = Field(alias="from")
    target: NodeId
    target_port: PortName = Field(alias="to")

    model_config = ConfigDict(frozen=True, extra="forbid")

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if self.source == self.target:
            raise ValueError("数据边不能连接自身")
        return self


class ControlEdge(BaseModel):
    source: NodeId
    target: NodeId
    trigger: ControlTrigger = ControlTrigger.ON_SUCCESS

    model_config = ConfigDict(frozen=True, extra="forbid")

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if self.source == self.target:
            raise ValueError("控制边不能触发自身")
        return self


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False, default=str).encode("utf-8")


@dataclass(frozen=True)
class Diagnostic:
    code: str
    level: Literal["error", "warning"]
    message: str
    node_id: str | None = None
    field: str | None = None

    def payload(self) -> dict[str, object]:
        return {"code": self.code, "level": self.level, "message": self.message,
                "node_id": self.node_id, "field": self.field}


class GraphInvalid(ValueError):
    """结构不合法；携带全部诊断，供 API 逐字段回显而不是只抛第一句。"""

    def __init__(self, errors: tuple[Diagnostic, ...]) -> None:
        summary = "；".join(item.message for item in errors[:3]) or "工作流图不合法"
        super().__init__(summary)
        self.errors = errors
        self.diagnostic_codes = tuple(item.code for item in errors)


class WorkflowGraph(Contract):
    """编辑态图。构造只保证形状合法；图语义由 ``validate()`` / ``compile()`` 判定。"""

    schema_version: Literal[1] = Field(default=WORKFLOW_SCHEMA_VERSION, alias="schema")
    nodes: tuple[WorkflowNode, ...] = Field(min_length=1, max_length=MAX_NODES)
    data_edges: tuple[DataEdge, ...] = Field(default=(), max_length=MAX_EDGES)
    control_edges: tuple[ControlEdge, ...] = Field(default=(), max_length=MAX_EDGES)

    model_config = ConfigDict(frozen=True, extra="forbid")

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        ids = [node.node_id for node in self.nodes]
        if len(set(ids)) != len(ids):
            raise ValueError("节点 ID 重复")
        return self

    # ---------------------------------------------------------------- 视图

    def node_map(self) -> dict[str, WorkflowNode]:
        return {node.node_id: node for node in self.nodes}

    def semantic_document(self) -> dict[str, object]:
        """去掉布局的稳定表示：已发布版本的身份只用这一份。"""
        return {
            "schema": WORKFLOW_SCHEMA_VERSION,
            "nodes": sorted(
                (
                    {
                        "id": node.node_id,
                        "kind": node.kind.value,
                        "label": node.label,
                        "gate": node.gate.value,
                        "config": node.config,
                    }
                    for node in self.nodes
                ),
                key=lambda item: str(item["id"]),
            ),
            "data_edges": sorted(
                (
                    {"source": edge.source, "from": edge.source_port,
                     "target": edge.target, "to": edge.target_port}
                    for edge in self.data_edges
                ),
                key=lambda item: (str(item["target"]), str(item["to"])),
            ),
            "control_edges": sorted(
                (
                    {"source": edge.source, "target": edge.target, "trigger": edge.trigger.value}
                    for edge in self.control_edges
                ),
                key=lambda item: (str(item["target"]), str(item["source"]), str(item["trigger"])),
            ),
        }

    def document(self) -> dict[str, object]:
        """含布局的完整草稿正文；CAS 与 dirty 判定以它为准。"""
        payload = self.semantic_document()
        nodes = self.node_map()
        for item in payload["nodes"]:
            position = nodes[str(item["id"])].position
            item["position"] = None if position is None else position.model_dump(mode="json")
        return payload

    def to_json(self) -> str:
        return json.dumps(self.document(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @property
    def checksum(self) -> Checksum:
        return text_bundle_digest(self.document())

    @property
    def semantic_checksum(self) -> Checksum:
        return text_bundle_digest(self.semantic_document())

    # ---------------------------------------------------------------- 校验

    def validate(self) -> tuple[Diagnostic, ...]:
        """结构错误与环境能力分开返回；发布只拒绝 error，warning 随响应透出。"""
        return (*self._check_structure(), *self._check_capabilities())

    def errors(self) -> tuple[Diagnostic, ...]:
        return tuple(item for item in self.validate() if item.level == "error")

    def warnings(self) -> tuple[Diagnostic, ...]:
        return tuple(item for item in self.validate() if item.level == "warning")

    def is_valid(self) -> bool:
        return not any(item.level == "error" for item in self.validate())

    def _check_structure(self) -> list[Diagnostic]:
        findings: list[Diagnostic] = []
        nodes = self.node_map()
        outputs: dict[str, dict[str, str]] = {}
        inputs: dict[str, dict[str, str]] = {}
        required: dict[str, tuple[str, ...]] = {}
        for node in self.nodes:
            spec = NODE_SPECS[node.kind]
            outputs[node.node_id] = dict(spec.outputs)
            inputs[node.node_id] = dict(spec.inputs)
            required[node.node_id] = spec.required_inputs
            try:
                spec.config_model.model_validate(node.config or {})
            except Exception as exc:  # noqa: BLE001 - 配置错误要变成逐节点诊断而不是 500
                findings.append(Diagnostic("node_config_invalid", "error",
                                           f"节点 {node.node_id} 配置不合法：{_brief(exc)}",
                                           node_id=node.node_id, field="config"))

        wired: set[tuple[str, str]] = set()
        seen_data: set[tuple[str, str, str, str]] = set()
        for edge in self.data_edges:
            key = (edge.source, edge.source_port, edge.target, edge.target_port)
            if key in seen_data:
                findings.append(Diagnostic("data_edge_duplicate", "error",
                                           f"数据边重复：{edge.source}.{edge.source_port} → "
                                           f"{edge.target}.{edge.target_port}", node_id=edge.target))
                continue
            seen_data.add(key)
            unknown = [item for item in (edge.source, edge.target) if item not in nodes]
            for item in unknown:
                findings.append(Diagnostic("data_edge_unknown_node", "error",
                                           f"数据边引用未知节点 {item}", node_id=item,
                                           field="data_edges"))
            if unknown:
                continue
            if edge.source_port not in outputs[edge.source]:
                findings.append(Diagnostic("data_edge_unknown_port", "error",
                                           f"{edge.source}.{edge.source_port} 不是有效输出端口",
                                           node_id=edge.source, field="from"))
                continue
            if edge.target_port not in inputs[edge.target]:
                findings.append(Diagnostic("data_edge_unknown_port", "error",
                                           f"{edge.target}.{edge.target_port} 不是有效输入端口",
                                           node_id=edge.target, field="to"))
                continue
            if outputs[edge.source][edge.source_port] != inputs[edge.target][edge.target_port]:
                findings.append(Diagnostic("data_edge_type_mismatch", "error",
                                           f"端口类型不匹配：{outputs[edge.source][edge.source_port]} → "
                                           f"{inputs[edge.target][edge.target_port]}",
                                           node_id=edge.target, field="to"))
                continue
            if (edge.target, edge.target_port) in wired:
                findings.append(Diagnostic("data_edge_multi_driver", "error",
                                           f"{edge.target}.{edge.target_port} 被多条数据边驱动",
                                           node_id=edge.target, field="to"))
                continue
            wired.add((edge.target, edge.target_port))

        for node in self.nodes:
            for port in required[node.node_id]:
                if (node.node_id, port) not in wired:
                    findings.append(Diagnostic("required_input_missing", "error",
                                               f"节点 {node.node_id} 缺少必需输入 {port}",
                                               node_id=node.node_id, field=port))

        seen_control: set[tuple[str, str, str]] = set()
        for edge in self.control_edges:
            key = (edge.source, edge.target, edge.trigger.value)
            if key in seen_control:
                findings.append(Diagnostic("control_edge_duplicate", "error",
                                           f"控制边重复：{edge.source} → {edge.target} ({edge.trigger.value})",
                                           node_id=edge.target))
                continue
            seen_control.add(key)
            unknown = [item for item in (edge.source, edge.target) if item not in nodes]
            for item in unknown:
                findings.append(Diagnostic("control_edge_unknown_node", "error",
                                           f"控制边引用未知节点 {item}", node_id=item,
                                           field="control_edges"))
            if unknown:
                continue
            if edge.trigger is ControlTrigger.ON_FAILURE and nodes[edge.source].kind not in VERDICT_KINDS:
                findings.append(Diagnostic("control_trigger_unsupported", "error",
                                           f"节点 {edge.source}（{nodes[edge.source].kind.value}）"
                                           "不产出真实判定，不能使用 on_failure 触发",
                                           node_id=edge.source, field="trigger"))

        cycle = _find_cycle(nodes, self.data_edges, self.control_edges)
        if cycle:
            findings.append(Diagnostic("graph_cycle", "error",
                                       "工作流存在循环依赖：" + " → ".join(cycle)))

        kinds = {node.kind for node in self.nodes}
        if not kinds & {WorkflowNodeKind.SIMULATION, WorkflowNodeKind.REVERIFICATION}:
            findings.append(Diagnostic("simulation_evidence_required", "error",
                                       "工作流必须包含仿真节点：形式/覆盖率/后端结论不得替代仿真 PASS"))
        patches = sum(1 for node in self.nodes if node.kind is WorkflowNodeKind.RTL_PATCH)
        if patches > MAX_REPAIR_GENERATIONS:
            findings.append(Diagnostic("repair_budget_exceeded", "error",
                                       f"RTL 补丁节点不得超过 {MAX_REPAIR_GENERATIONS} 个修复世代"))
        return findings

    def _check_capabilities(self) -> list[Diagnostic]:
        """结构之外的可解释性提示：不阻断发布，但必须在 UI 上如实展示。"""
        findings: list[Diagnostic] = []
        for node in self.nodes:
            spec = NODE_SPECS[node.kind]
            if spec.execution_stage is None:
                findings.append(Diagnostic("orchestration_only", "warning",
                                           f"节点 {node.node_id} 是编排节点，不调用 EDA 工具，"
                                           "其结论不能当作工具证据", node_id=node.node_id))
            if spec.requires_approval:
                findings.append(Diagnostic("approval_required", "warning",
                                           f"节点 {node.node_id} 需要人工批准，运行时会进入 WAITING_APPROVAL",
                                           node_id=node.node_id))
            if spec.execution_stage is not None and spec.kind not in {
                WorkflowNodeKind.LINT, WorkflowNodeKind.SIMULATION, WorkflowNodeKind.FORMAL,
                WorkflowNodeKind.SYNTHESIS, WorkflowNodeKind.NETLIST,
            }:
                findings.append(Diagnostic("backend_pending", "warning",
                                           f"节点 {node.node_id}（{node.kind.value}）的统一执行链路"
                                           "尚未接通，可发布但运行会报 NOT_READY", node_id=node.node_id))
        return findings

    # ---------------------------------------------------------------- 编译

    def compile(self) -> CompiledWorkflow:
        errors = [item for item in self._check_structure() if item.level == "error"]
        if errors:
            raise GraphInvalid(tuple(errors))
        batches = self._batches()
        payload = {
            "compiler_version": COMPILER_VERSION,
            "schema": WORKFLOW_SCHEMA_VERSION,
            "graph": self.semantic_document(),
            "batches": [list(batch) for batch in batches],
        }
        return CompiledWorkflow(
            graph=self,
            batches=batches,
            document=payload,
            dag_checksum=text_bundle_digest(payload),
        )

    def _batches(self) -> tuple[tuple[str, ...], ...]:
        """确定性分批：同一图永远得到同一 DAG，名称排序，不用插入顺序。"""
        node_ids = sorted(self.node_map())
        indegree = dict.fromkeys(node_ids, 0)
        downstream: dict[str, set[str]] = defaultdict(set)
        for source, target in self._adjacency():
            if target in downstream[source] or source == target:
                continue
            downstream[source].add(target)
            indegree[target] += 1
        ready = deque(sorted(key for key, count in indegree.items() if count == 0))
        batches: list[tuple[str, ...]] = []
        while ready:
            current = tuple(sorted(ready))
            ready.clear()
            batches.append(current)
            for key in current:
                for successor in sorted(downstream[key]):
                    indegree[successor] -= 1
                    if indegree[successor] == 0:
                        ready.append(successor)
        return tuple(batches)

    def _adjacency(self) -> list[tuple[str, str]]:
        pairs = [(edge.source, edge.target) for edge in self.data_edges]
        pairs += [(edge.source, edge.target) for edge in self.control_edges]
        return pairs


class CompiledWorkflow(BaseModel):
    """服务端编译产物；客户端提交不了这里的任何字段。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    graph: WorkflowGraph
    batches: tuple[tuple[str, ...], ...]
    document: dict[str, object]
    dag_checksum: Checksum

    @property
    def checksum(self) -> Checksum:
        return self.graph.semantic_checksum

    @property
    def compiler_version(self) -> int:
        return COMPILER_VERSION

    def node_kinds(self) -> dict[str, str]:
        return {node.node_id: node.kind.value for node in self.graph.nodes}

    def to_json(self) -> str:
        return json.dumps(self.document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _brief(exc: Exception) -> str:
    raw = str(exc).replace("\n", " ")
    return raw if len(raw) <= 240 else raw[:237] + "..."


def _find_cycle(
    nodes: dict[str, WorkflowNode],
    data_edges: tuple[DataEdge, ...],
    control_edges: tuple[ControlEdge, ...],
) -> tuple[str, ...]:
    adjacency: dict[str, list[str]] = {key: [] for key in nodes}
    for source, target in [(edge.source, edge.target) for edge in data_edges] + [
        (edge.source, edge.target) for edge in control_edges
    ]:
        if source in adjacency and target in adjacency and source != target:
            adjacency[source].append(target)
    state = dict.fromkeys(nodes, 0)
    trail: list[str] = []

    def visit(key: str) -> tuple[str, ...]:
        state[key] = 1
        trail.append(key)
        for successor in sorted(set(adjacency[key])):
            if state[successor] == 1:
                return (*trail[trail.index(successor):], successor)
            if state[successor] == 0:
                found = visit(successor)
                if found:
                    return found
        trail.pop()
        state[key] = 2
        return ()

    for key in sorted(nodes):
        if state[key] == 0:
            found = visit(key)
            if found:
                return found
    return ()


def graph_from_json(raw: str) -> WorkflowGraph:
    """反序列化存储正文；超界或未知 schema 立即失败，不做宽容降级。"""
    if len(raw.encode("utf-8")) > MAX_GRAPH_BYTES:
        raise ValueError("工作流图超过安全上限")
    return WorkflowGraph.model_validate_json(raw)


@dataclass(frozen=True)
class WorkflowDraftRecord:
    """草稿 head 或历史版本行；``base_version`` 记下它从哪个 head 派生。"""

    task_id: str
    scope: ResourceScope
    design_id: str
    version: int
    graph: WorkflowGraph
    checksum: str
    base_version: int
    message: str
    created_by: str
    created_at: datetime

    def __post_init__(self) -> None:
        if self.checksum != self.graph.checksum:
            raise ValueError("工作流草稿正文与 checksum 不一致")

    @property
    def semantic_checksum(self) -> Checksum:
        return self.graph.semantic_checksum


@dataclass(frozen=True)
class WorkflowVersionRecord:
    """已发布版本：不可变图正文 + 服务端编译出的 DAG。"""

    workflow_version_id: str
    task_id: str
    scope: ResourceScope
    design_id: str
    version: int
    graph: WorkflowGraph
    dag_document: dict[str, object]
    checksum: str
    dag_checksum: Checksum
    compiler_version: int
    message: str
    created_by: str
    created_at: datetime

    def __post_init__(self) -> None:
        if self.checksum != self.graph.semantic_checksum:
            raise ValueError("已发布工作流与语义摘要不一致")
        if self.compiler_version != COMPILER_VERSION:
            raise ValueError("已发布工作流的编译器版本未知")

    @property
    def stage_ids(self) -> tuple[str, ...]:
        return tuple(node_id for batch in _batches_of(self.dag_document) for node_id in batch)


def _batches_of(document: dict[str, object]) -> tuple[tuple[str, ...], ...]:
    raw = document.get("batches")
    if not isinstance(raw, list):
        raise ValueError("编译 DAG 缺少分批结果")
    return tuple(tuple(str(node_id) for node_id in batch) for batch in raw)


@dataclass(frozen=True)
class TaskBindingRecord:
    """Task 的默认 Revision / Plan / Workflow / Profile 指针；旧行从不被改写。"""

    task_id: str
    scope: ResourceScope
    design_id: str
    revision_id: str | None
    plan_version_id: str | None
    workflow_version_id: str | None
    simulator_profile_id: str | None
    binding_version: int
    checksum: str
    updated_by: str
    updated_at: datetime

    def payload(self) -> dict[str, object]:
        return {
            "revision_id": self.revision_id,
            "plan_version_id": self.plan_version_id,
            "workflow_version_id": self.workflow_version_id,
            "simulator_profile_id": self.simulator_profile_id,
        }

    @property
    def expected_checksum(self) -> Checksum:
        return text_bundle_digest(self.payload())


def capability_catalogue() -> tuple[dict[str, object], ...]:
    """给 Inspector 与节点库用的 schema 驱动目录：端口、配置 JSON Schema、能力标记。"""
    entries: list[dict[str, object]] = []
    for kind in WorkflowNodeKind:
        spec = NODE_SPECS[kind]
        entries.append(
            {
                "kind": kind.value,
                "display": spec.display,
                "inputs": [{"port": port, "artifact_type": artifact, "required": port in spec.required_inputs}
                           for port, artifact in spec.inputs],
                "outputs": [{"port": port, "artifact_type": artifact} for port, artifact in spec.outputs],
                "execution_stage": None if spec.execution_stage is None else spec.execution_stage.value,
                "verdict_source": spec.verdict_source,
                "requires_approval": spec.requires_approval,
                "requires_simulation_evidence": spec.requires_simulation_evidence,
                "consumes_revision": spec.consumes_revision,
                "config_schema": spec.config_model.model_json_schema(),
            }
        )
    return tuple(entries)


__all__ = [
    "COMPILER_VERSION",
    "WORKFLOW_MODEL_ID",
    "ControlEdge",
    "ControlTrigger",
    "DataEdge",
    "Diagnostic",
    "GateMode",
    "MAX_EDGES",
    "MAX_GRAPH_BYTES",
    "MAX_NODES",
    "MAX_REPAIR_GENERATIONS",
    "NODE_SPECS",
    "Position",
    "CompiledWorkflow",
    "GraphInvalid",
    "TaskBindingRecord",
    "VERDICT_KINDS",
    "WorkflowDraftRecord",
    "WorkflowGraph",
    "WorkflowNode",
    "WorkflowNodeKind",
    "WorkflowVersionRecord",
    "capability_catalogue",
    "graph_from_json",
]
