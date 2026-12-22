"""已发布 ``verification-workflow@1`` DAG → 统一执行侧可调度阶段图（P4-3）。

画布里的节点图**不是**可直接调度的阶段图：中间件按 ``platform_unified_stages`` 派发，
发布器按阶段端口复验证据。本模块把已发布版本（不可变图正文 + 服务端编译的 DAG）
确定性地编译成 ``Workflow``，并在编译过程中同时执行**批准目录闸**：

* 节点→阶段只走服务端 catalogue（``NODE_SPECS``），客户端写的任何 argv/镜像/路径都不参与；
* 只有本构建真正带容器执行器**且**带原生证据 parser 的阶段可以进入调度；
  其余阶段判 ``ConflictError``，绝不静默丢弃后声称等价（红线 8/9）；
* 编排节点（analysis / agent_debug / rtl_patch / reverification）需要审批或子 Run，
  统一执行器本轮未接通 → 明确拒绝；
* 阶段必须在 Simulator Profile 批准过，且 Plan 完整输入里登记了交付后端与配方；
  远程 Provider 仅接受固定版本的默认 Cocotb 合同。受管 Worker 在执行节点解析其他原生证据；
* 冻结输入是权威：节点配置里的 top / seed / repeats 与 Run 的固定输入不一致就拒绝，
  画布不能绕过 Plan 改运行参数。

同一版本 + 同一固定输入永远编译出同一阶段图（节点按已发布 DAG 顺序、端口按名称排序），
``plan_sha256`` 把这件事变成可核对的摘要，供发布器复验存储的阶段没有被改写。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError
from app.models.rtl_bundle import text_bundle_digest
from app.verification.plan_models import PlanInputPin, StageProvider
from app.verification.workflow_models import (
    NODE_SPECS,
    DataEdge,
    GraphInvalid,
    WorkflowNodeKind,
    WorkflowVersionRecord,
)
from app.workflow.unified.input_pin import RunInputPin
from app.workflow.unified.models import (
    Checksum,
    Port,
    StageEdge,
    StageKind,
    StageSpec,
    Workflow,
)

#: 批准目录：阶段 → 本构建真正实现的配方名。
#: 新增条目必须同时带来容器 runner（``app/scheduling/unified_simulation.py``）
#: 与原生证据 parser（``app/tools/eda``），否则等于给门禁开后门。
RUNNER_RECIPES: Mapping[StageKind, frozenset[str]] = MappingProxyType({
    StageKind.LINT: frozenset({"default"}),
    StageKind.SIMULATION: frozenset({"default"}),
    StageKind.FORMAL: frozenset({"default"}),
    StageKind.SYNTHESIS: frozenset({"default"}),
    StageKind.NETLIST: frozenset({"default"}),
})

#: 没有 ``execution_stage`` 的编排节点：需要人工审批、Agent 或子 Run 才能落地。
ORCHESTRATION_KINDS = frozenset({
    WorkflowNodeKind.ANALYSIS,
    WorkflowNodeKind.AGENT_DEBUG,
    WorkflowNodeKind.RTL_PATCH,
    WorkflowNodeKind.REVERIFICATION,
})

#: 阶段 → 证据 parser 标识。名字与 ``app/tools/eda`` 里的真实解析函数对齐，
#: 多一个条目就多一个必须同时交付的解析器；没列出的阶段进不了编译。
PARSER_BY_STAGE: Mapping[StageKind, str] = MappingProxyType({
    StageKind.LINT: "verilator-lint-report",
    StageKind.SIMULATION: "cocotb-results-xml",
    StageKind.FORMAL: "sby-native-status",
    StageKind.SYNTHESIS: "yosys-synthesis-report",
    StageKind.NETLIST: "netlistsvg-render",
})

#: 原生 parser 只对特定登记设计成立的阶段：``assess_advanced("formal")`` 的断言清单
#: 直接读 ``examples/<top>/formal/<top>_sva.sv`` 并限定 ``fifo_bmc`` 任务，
#: 换个 top 就不能拿它当证据。与其运行时报“不在登记范围”，不如编译时就拒。
DESIGN_SCOPED_PARSERS: Mapping[StageKind, frozenset[str]] = MappingProxyType({
    StageKind.FORMAL: frozenset({"fifo"}),
})


@dataclass(frozen=True)
class PublishedInputs:
    """Plan 级完整输入与 Run 级冻结副本在编译眼里是同一份事实。"""

    workflow_version_id: str | None
    simulator_profile_version_id: str | None
    providers: tuple[StageProvider, ...]
    expected_tests: int
    top_module: str | None
    seed: int | None
    repeats: int


def _inputs(pin: PlanInputPin | RunInputPin) -> PublishedInputs:
    """把 Plan 正文或 Run 冻结副本归一成编译输入。

    Run 侧只镜像了 Plan 完整正文，没绑定 Task/Plan 的入口（兼容旧 Job、回归派发）
    根本没有可编译的图，因此在这里就拒，不能拿空表当“输入已固定”。
    """

    plan_pin = pin.plan_pin if isinstance(pin, RunInputPin) else pin
    if plan_pin is None:
        raise ConflictError("固定输入没有镜像 Plan 的完整正文，无法编译已发布阶段图")
    if plan_pin.workflow_version_id is None:
        raise ConflictError("固定输入没有绑定已发布工作流版本，无法编译阶段图")
    return PublishedInputs(
        workflow_version_id=plan_pin.workflow_version_id,
        simulator_profile_version_id=plan_pin.simulator_profile_version_id,
        providers=tuple(plan_pin.providers), expected_tests=plan_pin.expected_tests,
        top_module=plan_pin.top_module, seed=plan_pin.seed, repeats=plan_pin.repeats,
    )


@dataclass(frozen=True)
class StageContract:
    """一个可调度阶段的完整合同：端口、交付后端、证据 parser 与重试上限。"""

    stage_id: str
    node_id: str
    kind: StageKind
    backend: str
    provider_id: str | None
    provider_version_id: str | None
    recipe: str
    parser: str
    inputs: tuple[tuple[str, str], ...]
    outputs: tuple[tuple[str, str], ...]
    max_attempts: int

    def input_name(self, artifact_type: str) -> str | None:
        """按产物类型找输入端口名；已发布图的端口名与历史受管图不必同名。"""

        matches = [name for name, kind_type in self.inputs if kind_type == artifact_type]
        return matches[0] if len(matches) == 1 else None

    def output(self) -> tuple[str, str]:
        if len(self.outputs) != 1:
            raise ConflictError("可调度阶段必须只有一个原生输出端口")
        return self.outputs[0]


@dataclass(frozen=True)
class PublishedStagePlan:
    """编译产物：可派发的工作流 + 发布器要逐阶段核对的合同表。"""

    workflow: Workflow
    contracts: Mapping[str, StageContract]
    workflow_version_id: str | None
    simulator_profile_version_id: str | None
    dag_checksum: Checksum
    expected_tests: int
    top_module: str | None
    seed: int | None
    repeats: int
    plan_sha256: Checksum

    @property
    def stage_ids(self) -> tuple[str, ...]:
        return tuple(self.workflow.stage_order())

    def contract(self, stage_id: str) -> StageContract:
        try:
            return self.contracts[stage_id]
        except KeyError as exc:
            raise ArtifactIntegrityError("运行内的阶段不在已发布工作流里", stage_id=stage_id) from exc

    def kinds(self) -> tuple[StageKind, ...]:
        return tuple(self.contracts[stage_id].kind for stage_id in self.stage_ids)

    def parsers(self) -> tuple[str, ...]:
        return tuple(self.contract(stage_id).parser for stage_id in self.stage_ids)


def _batches(version: WorkflowVersionRecord, compiled_batches: tuple[tuple[str, ...], ...]) -> tuple[str, ...]:
    """比对存储的 DAG 分批与服务端重编译结果；只认存储侧丢字段/改顺序。"""

    try:
        stored = version.stage_ids
    except ValueError as exc:  # 存行没有分批结果：不是「请求不对」，是存储事故
        raise ArtifactIntegrityError("已发布工作流没有可用的 DAG 分批结果") from exc
    if len(stored) != len(set(stored)):
        raise ArtifactIntegrityError("已发布工作流的存储 DAG 含重复节点")
    flat = tuple(node_id for batch in compiled_batches for node_id in batch)
    if stored != flat:
        raise ArtifactIntegrityError("已发布工作流与存储的 DAG 分批顺序不一致")
    return flat


def _require_provider(pin: PublishedInputs, stage: StageKind, node_id: str) -> StageProvider:
    for entry in pin.providers:
        if entry.stage is not stage:
            continue
        if entry.backend != "local":
            if entry.provider_version_id is None:
                raise ConflictError(
                    "远端 EDA 绑定必须固定到不可变的 Provider 版本，不能只记录会移动的 provider_id。",
                    stage=str(stage), node_id=node_id, provider_id=entry.provider_id,
                )
            if (entry.backend == "provider" and stage is StageKind.SIMULATION
                    and entry.recipe == "default"):
                # Unified runtime has a remote Cocotb path. Other remote stages
                # stay out until each has its own native evidence parser.
                return entry
            raise ConflictError(
                "远程 Provider 当前只接入 default Cocotb 仿真；其他阶段仍需各自的原生证据发布器。",
                stage=str(stage), node_id=node_id, backend=entry.backend,
                provider_id=entry.provider_id, provider_version_id=entry.provider_version_id,
                recipe=entry.recipe,
            )
        if entry.recipe not in RUNNER_RECIPES[stage]:
            raise ConflictError(
                "配方不在批准目录内", stage=str(stage), node_id=node_id, recipe=entry.recipe
            )
        return entry
    raise ConflictError("阶段未在 Plan 完整输入里登记交付后端", stage=str(stage), node_id=node_id)


def _require_config_matches_pin(node_kind: WorkflowNodeKind, config: dict[str, object],
                                pin: PublishedInputs) -> None:
    """画布配置只能收紧、不能改写冻结输入。

    ``config`` 已经过 ``NODE_SPECS[kind].config_model`` 校验（图编译时做的），
    因此这里的键一定在该节点 schema 内，不需要再防未知键。
    """

    top = config.get("top_module")
    if top is not None and pin.top_module is not None and str(top) != pin.top_module:
        raise ConflictError("节点 top 与固定输入不一致", top_module=str(top), pinned=pin.top_module)
    seed = config.get("seed")
    if seed is not None and pin.seed is not None and int(seed) != pin.seed:
        raise ConflictError("节点随机种子与固定输入不一致", seed=seed, pinned=pin.seed)
    if seed is not None and pin.seed is None:
        raise ConflictError("节点要求固定种子，但 Plan 完整输入没有给出", seed=seed)
    repeats = config.get("repeats")
    if repeats is not None and int(repeats) != pin.repeats:
        raise ConflictError("节点重复次数与固定输入不一致", repeats=repeats, pinned=pin.repeats)


def _abort_unschedulable(reasons: Mapping[str, str], scheduled: Mapping[str, StageKind],
                         data_edges: Iterable[DataEdge]) -> None:
    """有任何节点进不了调度就整体拒绝，并说明它是不是别人的上游。

    被丢弃的上游会让下游阶段的必需产物凭空消失，比「少跑一个阶段」严重得多，
    所以上游命中时给出更具体的结论，绝不静默裁掉这条边（红线 8/9）。
    """

    for edge in sorted(data_edges, key=lambda item: (item.target, item.target_port)):
        if edge.target in scheduled and (reason := reasons.get(edge.source)):
            raise ConflictError(
                "可调度阶段依赖了被丢弃的节点，不能静默丢数据",
                upstream=f"{edge.source}.{edge.source_port}", downstream=f"{edge.target}.{edge.target_port}",
                reason=reason,
            )
    raise ConflictError("已发布工作流有节点无法进入统一调度",
                        nodes=", ".join(f"{key}（{reasons[key]}）" for key in sorted(reasons)))


def _require_parser_scope(stage: StageKind, top_module: str | None, node_id: str) -> None:
    allowed = DESIGN_SCOPED_PARSERS.get(stage)
    if allowed is None:
        return
    if top_module not in allowed:
        raise ConflictError(
            "该阶段的原生证据 parser 只覆盖登记设计，不能用于当前 Top",
            stage=str(stage), node_id=node_id, top_module=top_module,
            registered=", ".join(sorted(allowed)),
        )


def compile_published_workflow(
    *,
    version: WorkflowVersionRecord,
    pin: PlanInputPin | RunInputPin,
    profile: str,
    profile_version: int,
    approved_stages: Iterable[str] = (),
) -> PublishedStagePlan:
    """把已发布 DAG 编译成可派发阶段图；任何越界都拒绝，不做部分编译。"""

    if not profile or profile_version < 1:
        raise InvalidRequestError("受管运行必须给出运行标识与版本")
    if isinstance(approved_stages, str):
        # 漏写逗号会让 "simulation" 被逐字符展开，批准集直接变成一堆假阶段名。
        raise InvalidRequestError("批准阶段集合必须是数组，不能是单个字符串")
    approved = {str(item) for item in approved_stages}
    inputs = _inputs(pin)
    if version.workflow_version_id != inputs.workflow_version_id:
        # 阶段图必须就是冻结输入绑定的那个版本，否则编译结果与 Run 无关。
        raise ArtifactIntegrityError("已发布工作流版本与固定输入绑定的不是同一个")
    try:
        compiled = version.graph.compile()
    except GraphInvalid as exc:
        raise ArtifactIntegrityError("已发布工作流的 DAG 不再合法") from exc
    except ValueError as exc:
        raise ArtifactIntegrityError("已发布工作流无法重新编译") from exc
    if compiled.dag_checksum != version.dag_checksum:
        raise ArtifactIntegrityError("已发布工作流与存储的 DAG 摘要不一致")
    order = _batches(version, compiled.batches)

    nodes = version.graph.node_map()
    scheduled: dict[str, StageKind] = {}
    reasons: dict[str, str] = {}
    for node_id in order:
        node = nodes[node_id]
        spec = NODE_SPECS[node.kind]
        if spec.execution_stage is None:
            reasons[node_id] = (
                "编排节点（尚未接入统一执行器）" if node.kind in ORCHESTRATION_KINDS
                else f"节点类型 {node.kind.value} 没有可调度的执行阶段"
            )
            continue
        stage = spec.execution_stage
        if stage not in RUNNER_RECIPES:
            reasons[node_id] = f"阶段 {stage.value} 的执行链路与证据 parser 未接通"
            continue
        if str(stage) not in approved:
            reasons[node_id] = f"阶段 {stage.value} 未在 Simulator Profile 批准"
            continue
        _require_config_matches_pin(node.kind, dict(node.config), inputs)
        _require_parser_scope(stage, inputs.top_module, node_id)
        scheduled[node_id] = stage

    if reasons:
        _abort_unschedulable(reasons, scheduled, version.graph.data_edges)

    wired: dict[str, dict[str, str]] = {node_id: {} for node_id in scheduled}
    for edge in version.graph.data_edges:
        if edge.target not in scheduled:
            continue
        # 到这里上游一定同属 scheduled（否则 _abort_unschedulable 已经拒绝），
        # 端口类型由图校验保证匹配，这里只把 catalogue 里的产物类型带进合同。
        wired[edge.target][edge.target_port] = _output_type(nodes[edge.source].kind, edge.source_port)

    stages: list[StageSpec] = []
    contracts: dict[str, StageContract] = {}
    for node_id, stage in sorted(scheduled.items(), key=lambda item: order.index(item[0])):
        spec = NODE_SPECS[nodes[node_id].kind]
        entry = _require_provider(inputs, stage, node_id)
        inputs_map = tuple(Port(name=name, artifact_type=artifact)
                           for name, artifact in sorted(wired[node_id].items()))
        outputs = tuple(Port(name=name, artifact_type=artifact) for name, artifact in spec.outputs)
        stages.append(StageSpec(
            stage_id=node_id, kind=stage, inputs=inputs_map, outputs=outputs, max_attempts=entry.max_attempts,
        ))
        contracts[node_id] = StageContract(
            stage_id=node_id, node_id=node_id, kind=stage, backend=entry.backend, recipe=entry.recipe,
            provider_id=None if entry.provider_id is None else str(entry.provider_id),
            provider_version_id=None if entry.provider_version_id is None else str(entry.provider_version_id),
            parser=PARSER_BY_STAGE[stage],
            inputs=tuple(sorted((port.name, port.artifact_type) for port in inputs_map)),
            outputs=tuple(sorted((port.name, port.artifact_type) for port in outputs)),
            max_attempts=entry.max_attempts,
        )

    edges = tuple(
        StageEdge(
            upstream_id=edge.source, output_name=edge.source_port,
            downstream_id=edge.target, input_name=edge.target_port,
        )
        for edge in sorted(version.graph.data_edges, key=lambda item: (item.target, item.target_port))
        if edge.source in scheduled and edge.target in scheduled
    )
    try:
        workflow = Workflow(
            workflow_id=_workflow_identity(profile, stages, edges, version.dag_checksum),
            version=profile_version, stages=tuple(stages), edges=edges,
        )
    except ValueError as exc:
        raise ConflictError("已发布工作流无法转换为可调度阶段图", reason=str(exc)) from exc

    document = _digest_document(
        workflow=workflow, dag_checksum=version.dag_checksum,
        workflow_version_id=inputs.workflow_version_id,
        simulator_profile_version_id=inputs.simulator_profile_version_id,
        contracts=contracts, expected_tests=inputs.expected_tests,
        top_module=inputs.top_module, seed=inputs.seed, repeats=inputs.repeats,
    )
    return PublishedStagePlan(
        workflow=workflow, contracts=MappingProxyType(contracts),
        workflow_version_id=inputs.workflow_version_id,
        simulator_profile_version_id=inputs.simulator_profile_version_id,
        dag_checksum=version.dag_checksum, expected_tests=inputs.expected_tests,
        top_module=inputs.top_module, seed=inputs.seed, repeats=inputs.repeats,
        plan_sha256=text_bundle_digest(document),
    )


def _workflow_identity(
    profile: str, stages: Iterable[StageSpec], edges: Iterable[StageEdge], dag_checksum: str,
) -> str:
    """画布编译出的阶段图按内容命名，不顶着 profile 的名字登记。

    ``platform_unified_workflows`` 的主键是 (workflow_id, version) 且全局唯一：沿用
    profile 当身份，会让同一部署里的第二张画布撞进同一行，被判定成「已登记其他定义」——
    不同 Design/Task 的 Run 互相打死。身份取自阶段图内容摘要，同一张图仍可幂等重登记，
    不同图各占一行；固定模板（``MANAGED_WORKFLOWS``）继续占用 profile 本身。
    """
    digest = text_bundle_digest({
        "dag": dag_checksum,
        "stages": [stage.model_dump(mode="json") for stage in stages],
        "edges": [edge.model_dump(mode="json") for edge in edges],
    }).removeprefix("sha256:")
    slug = "".join(ch if ch in "abcdefghijklmnopqrstuvwxyz0123456789" else "-" for ch in profile.lower())
    slug = slug.strip("-") or "run"
    if not slug[0].isalpha():
        slug = f"p-{slug}"
    return f"{slug[:32].rstrip('-')}-dag-{digest[:16]}"


def _output_type(kind: WorkflowNodeKind, port: str) -> str:
    for name, artifact_type in NODE_SPECS[kind].outputs:
        if name == port:
            return artifact_type
    raise ArtifactIntegrityError("已发布图连接了 catalogue 之外的输出端口", node_kind=str(kind), port=port)


def _digest_document(
    *, workflow: Workflow, dag_checksum: str, workflow_version_id: str | None,
    simulator_profile_version_id: str | None, contracts: Mapping[str, StageContract],
    expected_tests: int, top_module: str | None, seed: int | None, repeats: int,
) -> dict[str, object]:
    order = workflow.stage_order()
    return {
        "workflow": workflow.definition(),
        "dag_checksum": dag_checksum,
        "workflow_version_id": workflow_version_id,
        "simulator_profile_version_id": simulator_profile_version_id,
        "expected_tests": expected_tests,
        "top_module": top_module,
        "seed": seed,
        "repeats": repeats,
        "contracts": [
            {
                "stage_id": contracts[key].stage_id, "kind": str(contracts[key].kind),
                "backend": contracts[key].backend, "recipe": contracts[key].recipe,
                "provider_id": contracts[key].provider_id,
                "provider_version_id": contracts[key].provider_version_id,
                "parser": contracts[key].parser,
                "inputs": list(contracts[key].inputs), "outputs": list(contracts[key].outputs),
                "max_attempts": contracts[key].max_attempts,
            }
            for key in order
        ],
    }


def require_published_stage(stage: StageSpec, plan: PublishedStagePlan) -> StageContract:
    """发布器复验：存储里的阶段形状必须与已发布 DAG 编译结果逐字段相同。"""

    contract = plan.contract(stage.stage_id)
    actual_inputs = tuple((port.name, port.artifact_type) for port in stage.inputs)
    actual_outputs = tuple((port.name, port.artifact_type) for port in stage.outputs)
    if (stage.kind is not contract.kind or stage.max_attempts != contract.max_attempts
            or actual_inputs != contract.inputs or actual_outputs != contract.outputs):
        raise ArtifactIntegrityError("运行内的阶段与已发布工作流合同不一致", stage_id=stage.stage_id)
    return contract


__all__ = [
    "DESIGN_SCOPED_PARSERS",
    "ORCHESTRATION_KINDS",
    "PARSER_BY_STAGE",
    "RUNNER_RECIPES",
    "PublishedInputs",
    "PublishedStagePlan",
    "StageContract",
    "compile_published_workflow",
    "require_published_stage",
]
