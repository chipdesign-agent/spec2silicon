"""已发布 DAG → 可调度阶段图的单测（P4-3）。

这里盯的是三道闸的**拒绝语义**：批准目录、交付后端登记、冻结输入权威性；
以及「同一版本 + 同一固定输入永远同一阶段图」这条可核对性质。
存储侧（真正的 Run 阶段行写入与读回）在
``tests/integration/test_unified_published_dispatch_mysql.py`` 里覆盖。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanInputPin
from app.verification.workflow_evolution import EvolutionRequest, Observation, WorkflowEvolution
from app.verification.workflow_service import VerificationWorkflowService
from app.verification.workflow_models import (
    COMPILER_VERSION,
    WorkflowGraph,
    WorkflowNode,
    WorkflowVersionRecord,
)
from app.workflow.unified.input_pin import RunInputPin
from app.workflow.unified.models import Port, StageKind
from app.workflow.unified.published import (
    RUNNER_RECIPES,
    PublishedStagePlan,
    StageContract,
    compile_published_workflow,
    require_published_stage,
)

ACTOR = "user:published"
NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
SCOPE = ResourceScope.workspace_scope("published", "chip", "w-1", ACTOR)
# StableId 只接受小写十六进制 32 位，所以用不同 hex 数字区分身份。
PVER = "f" * 32
DESIGN = "d" * 32
TASK = "a" * 32
PLAN = "b" * 32
REVISION = "c" * 32
WVER = "e" * 32

#: 本构建真正带 runner + 原生 parser 的五个阶段，也是全链用例的批准集。
APPROVED = ("lint", "simulation", "formal", "synthesis", "netlist")
FULL = ("lint", "simulation", "formal", "synthesis", "netlist")
FULL_EDGES = (
    {"source": "simulation", "from": "results", "target": "formal", "to": "sim"},
    {"source": "synthesis", "from": "netlist_json", "target": "netlist", "to": "netlist"},
)


def _graph(
    kinds: tuple[str, ...],
    *,
    edges: tuple[dict[str, str], ...] = (),
    configs: dict[str, dict[str, object]] | None = None,
) -> WorkflowGraph:
    nodes = [
        WorkflowNode.model_validate({"id": kind, "kind": kind,
                                     "config": (configs or {}).get(kind, {})})
        for kind in kinds
    ]
    return WorkflowGraph.model_validate({"nodes": nodes, "data_edges": [dict(item) for item in edges]})


def _version(
    kinds: tuple[str, ...],
    *,
    edges: tuple[dict[str, str], ...] = (),
    configs: dict[str, dict[str, object]] | None = None,
) -> WorkflowVersionRecord:
    graph = _graph(kinds, edges=edges, configs=configs)
    compiled = graph.compile()
    return WorkflowVersionRecord(
        workflow_version_id=WVER, task_id=TASK, scope=SCOPE, design_id=DESIGN, version=2,
        graph=graph, dag_document=compiled.document, checksum=graph.semantic_checksum,
        dag_checksum=compiled.dag_checksum, compiler_version=COMPILER_VERSION,
        message="", created_by=ACTOR, created_at=NOW,
    )


def _raw_version(graph: WorkflowGraph, *, batches: list[list[str]], dag_checksum: str) -> WorkflowVersionRecord:
    """直接拼一行「已发布版本」：用来测存储行与图正文不一致时的 fail-closed。"""

    return WorkflowVersionRecord(
        workflow_version_id=WVER, task_id=TASK, scope=SCOPE, design_id=DESIGN, version=2,
        graph=graph, dag_document={"batches": batches}, checksum=graph.semantic_checksum,
        dag_checksum=dag_checksum, compiler_version=COMPILER_VERSION,
        message="", created_by=ACTOR, created_at=NOW,
    )


def _pin(**overrides: object) -> PlanInputPin:
    base: dict[str, object] = {
        "revision_id": REVISION,
        "workflow_version_id": WVER,
        "resources": {"cpus": 2, "memory_mib": 4096, "timeout_s": 900},
        "providers": [{"stage": stage, "backend": "local", "recipe": "default"} for stage in APPROVED],
        "assets": {
            "files": [{"path": "tb/test_fifo.py", "role": "testbench",
                       "checksum": "sha256:" + "1" * 64, "size_bytes": 1200}],
            "expected_tests": 7,
        },
        "top_module": "fifo",
        "seed": 7,
        "repeats": 2,
    }
    base.update(overrides)
    return PlanInputPin.model_validate(base)


def _run_pin(plan: PublishedStagePlan, pin: PlanInputPin, *, reason: str | None = None) -> RunInputPin:
    """构造 Run 级冻结副本：字段名与受管提交入口写入的一致。"""

    resources = {"cpus": 2, "memory_mib": 4096, "timeout_s": 900}
    base: dict[str, object] = {
        "design_id": DESIGN, "revision_id": REVISION,
        "snapshot_hash": "sha256:" + "3" * 64, "binding_checksum": "sha256:" + "4" * 64,
        "workflow_id": plan.workflow.workflow_id, "workflow_version": plan.workflow.version,
        "workflow_sha256": plan.workflow.checksum,
        "runtime_profile": "managed-eda", "runtime_profile_version": 2,
        "requested_resources": resources, "approved_resources": resources,
        "top_module": pin.top_module, "accept_clamp": False,
    }
    if reason is not None:
        return RunInputPin.model_validate({**base, "source": "unbound", "reasons": (reason,)})
    return RunInputPin.model_validate({
        **base, "source": "plan", "task_id": TASK, "plan_version_id": PLAN,
        "plan_version": 3, "plan_checksum": pin.checksum, "plan_pin": pin,
    })


def _compile(
    *,
    kinds: tuple[str, ...] = FULL,
    edges: tuple[dict[str, str], ...] = FULL_EDGES,
    configs: dict[str, dict[str, object]] | None = None,
    pin: PlanInputPin | None = None,
    approved: tuple[str, ...] = APPROVED,
    **kwargs: object,
) -> PublishedStagePlan:
    defaults: dict[str, object] = {
        "profile": "verilator-default", "profile_version": 3, "approved_stages": approved,
    }
    defaults.update(kwargs)
    return compile_published_workflow(
        version=_version(kinds, edges=edges, configs=configs),
        pin=pin or _pin(),
        **defaults,  # type: ignore[arg-type]
    )


def test_evolution_changes_prompt_and_ranking_from_history_and_compiles_candidates(monkeypatch) -> None:
    base = _graph(("simulation",))
    pin = _pin()
    reference = _run_pin(_compile(kinds=("simulation",), edges=(), pin=pin), pin)
    published = Mock()
    published.approved_stages.return_value = APPROVED
    service = WorkflowEvolution(VerificationWorkflowService(Mock()), Mock(), Mock(), published)
    rows = tuple(Observation(
        run_id=key * 32, workflow_digest="sha256:" + key * 64,
        manifest_checksum="sha256:" + key * 64, duration_seconds=12,
        passed_kinds=("simulation",), failed_kinds=(),
    ) for key in ("1", "2"))
    request = EvolutionRequest(revision_id=REVISION, history_run_ids=(rows[0].run_id,), objective="Inspect netlist")
    batch = {
        "candidates": [
            {"nodes": [{"id": "extra", "kind": "synthesis"}],
             "control_edges": [{"source": "simulation", "target": "extra"}]},
            {"nodes": [{"id": "renamed", "kind": "synthesis"}],
             "control_edges": [{"source": "simulation", "target": "renamed"}]},
            {"nodes": [{"id": "probe", "kind": "lint"}],
             "control_edges": [{"source": "probe", "target": "simulation"}]},
        ],
    }
    import json
    client = Mock()
    client.generate.return_value = json.dumps(batch)

    def propose(history):
        monkeypatch.setattr(service, "_history", lambda *_: (history, reference))
        return service.propose(scope=SCOPE, design_id=DESIGN, task_id=TASK, base=base, request=request, client=client)

    latency = propose(rows)
    assert latency.generator_policy == "latency"
    assert latency.ranking_policy == "shortest-dependency-chain"
    assert len(latency.candidates) == 1 and latency.rejected == 2
    assert latency.candidates[0].graph.nodes[0] == base.nodes[0]
    assert latency.candidates[0].graph.compile().batches == (("simulation",), ("extra",))
    assert "Generation policy: latency" in client.generate.call_args.kwargs["prompt"]

    failed = propose((rows[0].model_copy(update={"failed_kinds": ("formal",)}),))
    assert failed.generator_policy == "failure-evidence"
    assert failed.ranking_policy == "smallest-extension"
    assert "recurring formal failures" in client.generate.call_args.kwargs["prompt"]


def test_evolution_does_not_read_foreign_task_manifest() -> None:
    runs, manifests = Mock(), Mock()
    runs.get.return_value = SimpleNamespace(
        design_id=DESIGN, design_revision_id=REVISION, verification_task_id="f" * 32,
    )
    service = WorkflowEvolution(Mock(), runs, manifests, Mock())
    request = EvolutionRequest(revision_id=REVISION, history_run_ids=("1" * 32,), objective="Explore")
    from app.errors import ResourceNotFoundError
    with pytest.raises(ResourceNotFoundError):
        service._history(SCOPE, DESIGN, TASK, request)
    manifests.read_document.assert_not_called()


def test_full_chain_compiles_with_canvas_port_names() -> None:
    plan = _compile()
    order = plan.stage_ids
    assert set(order) == set(FULL)
    assert order.index("simulation") < order.index("formal")
    assert order.index("synthesis") < order.index("netlist")
    assert plan.kinds() == tuple(plan.contract(key).kind for key in order)

    formal = plan.contract("formal")
    # 已发布图的端口名来自画布 catalogue，不是历史受管图的 legacy 名。
    assert formal.input_name("cocotb-results") == "sim"
    assert ("results", "cocotb-results") not in formal.inputs
    assert formal.output() == ("formal_status", "sby-status")
    netlist = plan.contract("netlist")
    assert netlist.input_name("yosys-netlist") == "netlist"
    assert ("netlist_json", "yosys-netlist") not in netlist.inputs
    # 无输入的阶段不会被补上历史端口。
    assert plan.contract("simulation").inputs == ()

    assert {(edge.upstream_id, edge.downstream_id) for edge in plan.workflow.edges} == {
        ("simulation", "formal"), ("synthesis", "netlist"),
    }
    assert [artifact for _, artifact in plan.contract("synthesis").outputs] == ["yosys-netlist"]
    assert plan.workflow_version_id == WVER
    assert plan.expected_tests == 7 and plan.top_module == "fifo"
    assert plan.seed == 7 and plan.repeats == 2


def test_plan_digest_is_deterministic_and_input_sensitive() -> None:
    first = _compile()
    second = _compile()
    assert first.plan_sha256 == second.plan_sha256
    assert first.workflow.checksum == second.workflow.checksum

    # 更大的批准集合不改变调度结果，因此摘要必须稳定。
    wider = _compile(approved=(*APPROVED, "coverage"))
    assert wider.plan_sha256 == first.plan_sha256

    # 冻结输入里的每一项都进入摘要：换任一维度都是另一个运行计划。
    assert _compile(pin=_pin(repeats=3)).plan_sha256 != first.plan_sha256
    assert _compile(pin=_pin(seed=None)).plan_sha256 != first.plan_sha256
    # 带 formal 的图不能丢 top（parser 只覆盖 fifo），所以在 lint+simulation 上比 top 维度。
    pair = {"kinds": ("simulation", "lint"), "edges": (), "approved": ("simulation", "lint")}
    assert _compile(**pair).plan_sha256 != _compile(pin=_pin(top_module=None), **pair).plan_sha256
    assert _compile(pin=_pin(assets={
        "files": [{"path": "tb/test_fifo.py", "role": "testbench",
                   "checksum": "sha256:" + "1" * 64, "size_bytes": 1200}],
        "expected_tests": 9,
    })).plan_sha256 != first.plan_sha256
    # 重试上限是合同的一部分，改它等于改运行计划。
    retry = _pin(providers=[
        {"stage": stage, "backend": "local", "recipe": "default",
         "max_attempts": 3 if stage == "simulation" else 1} for stage in APPROVED
    ])
    assert _compile(pin=retry).plan_sha256 != first.plan_sha256


def test_unapproved_stage_without_dependents_is_refused() -> None:
    with pytest.raises(ConflictError, match="未在 Simulator Profile") as exc:
        _compile(approved=("lint", "simulation", "formal", "netlist"))
    assert "synthesis" in str(exc.value)


def test_dropped_upstream_of_a_scheduled_stage_is_refused_by_name() -> None:
    # netlist 仍在批准集里，但它依赖的 synthesis 被丢弃 → 不能说「少跑一步也算过」。
    with pytest.raises(ConflictError, match="被丢弃的节点") as exc:
        _compile(approved=("lint", "simulation", "formal", "netlist"))
    assert "synthesis.netlist_json" in str(exc.value)


def test_orchestration_nodes_are_not_silently_dropped() -> None:
    with pytest.raises(ConflictError, match="编排节点"):
        _compile(
            kinds=(*FULL, "agent_debug"),
            edges=(*FULL_EDGES, {"source": "simulation", "from": "results",
                                 "target": "agent_debug", "to": "sim"}),
        )


def test_stage_without_runner_or_parser_is_refused() -> None:
    for stage, deps in (("coverage", (("simulation", "results", "sim"),)),
                        ("mutation", (("simulation", "results", "sim"),)),
                        ("schematic", (("synthesis", "netlist_json", "netlist"),))):
        assert stage not in {str(key) for key in RUNNER_RECIPES}
        edges = tuple(FULL_EDGES) + tuple(
            {"source": source, "from": source_port, "target": stage, "to": target_port}
            for source, source_port, target_port in deps
        )
        with pytest.raises(ConflictError, match="未接通") as exc:
            _compile(kinds=(*FULL, stage), edges=edges, approved=(*APPROVED, stage))
        assert f"阶段 {stage}" in str(exc.value)


def test_remote_backend_requires_a_version_and_only_accepts_cocotb() -> None:
    pin = _pin(providers=[
        {"stage": "lint", "backend": "local", "recipe": "default"},
        {"stage": "formal", "backend": "local", "recipe": "default"},
        {"stage": "synthesis", "backend": "local", "recipe": "default"},
        {"stage": "netlist", "backend": "local", "recipe": "default"},
        {"stage": "simulation", "backend": "provider", "provider_id": "eda-1", "recipe": "default"},
    ])
    with pytest.raises(ConflictError, match="不可变的 Provider 版本") as exc:
        _compile(kinds=("simulation", "lint"), edges=(), approved=("lint", "simulation"), pin=pin)
    assert "provider" in str(exc.value)
    for stage in ("simulation", "lint", "synthesis"):
        version = "a" * 32
        pinned = _pin(providers=[
            {"stage": name, "backend": "provider", "provider_id": "eda-1", "provider_version_id": version}
            if name == stage else {"stage": name, "backend": "local"}
            for name in ("simulation", "lint", "formal", "synthesis", "netlist")
        ])
        if stage == "simulation":
            plan = _compile(pin=pinned)
            assert any(plan.contract(key).provider_version_id == version for key in plan.stage_ids)
        else:
            with pytest.raises(ConflictError, match="只接入 default Cocotb"):
                _compile(pin=pinned)


def test_recipe_outside_the_catalogue_is_refused() -> None:
    pin = _pin(providers=[
        {"stage": "lint", "backend": "local", "recipe": "custom"},
        {"stage": "simulation", "backend": "local", "recipe": "default"},
    ])
    with pytest.raises(ConflictError, match="配方不在批准目录内") as exc:
        _compile(kinds=("simulation", "lint"), edges=(), approved=("lint", "simulation"), pin=pin)
    assert "custom" in str(exc.value)


def test_stage_without_registered_backend_is_refused() -> None:
    pin = _pin(providers=[{"stage": "simulation", "backend": "local", "recipe": "default"}])
    with pytest.raises(ConflictError, match="登记交付后端") as exc:
        _compile(kinds=("simulation", "lint"), edges=(), approved=("lint", "simulation"), pin=pin)
    assert "lint" in str(exc.value)


@pytest.mark.parametrize(("kind", "config", "message"), [
    ("simulation", {"top_module": "other_core"}, "top 与固定输入不一致"),
    ("synthesis", {"top_module": "other_core"}, "top 与固定输入不一致"),
    ("simulation", {"seed": 9}, "随机种子与固定输入不一致"),
    ("simulation", {"repeats": 5}, "重复次数与固定输入不一致"),
])
def test_node_config_cannot_rewrite_frozen_inputs(kind: str, config: dict[str, object],
                                                 message: str) -> None:
    kinds = tuple(dict.fromkeys(("simulation", kind)))
    with pytest.raises(ConflictError, match=message):
        _compile(kinds=kinds, edges=(), approved=kinds, configs={kind: config},
                 pin=_pin(providers=[{"stage": item, "backend": "local", "recipe": "default"}
                                     for item in kinds]))


def test_node_config_without_seed_is_refused_when_plan_has_none() -> None:
    with pytest.raises(ConflictError, match="没有给出"):
        _compile(kinds=("simulation",), edges=(), configs={"simulation": {"seed": 4}},
                 approved=("simulation",),
                 pin=_pin(seed=None, providers=[
                     {"stage": "simulation", "backend": "local", "recipe": "default"}]))


def test_matching_node_config_is_accepted() -> None:
    plan = _compile(kinds=("simulation",), edges=(), configs={"simulation": {"top_module": "fifo",
                                                                            "seed": 7, "repeats": 2}},
                    approved=("simulation",),
                    pin=_pin(providers=[{"stage": "simulation", "backend": "local", "recipe": "default"}]))
    assert plan.contract("simulation").kind is StageKind.SIMULATION


def test_empty_workflow_identity_is_a_request_error() -> None:
    with pytest.raises(InvalidRequestError, match="运行标识"):
        _compile(profile="", profile_version=1)
    with pytest.raises(InvalidRequestError, match="运行标识"):
        _compile(profile="verilator-default", profile_version=0)


def test_approval_set_must_be_a_collection() -> None:
    # 防止 approved_stages="simulation" 被逐字符展开成一个假的批准集。
    with pytest.raises(InvalidRequestError, match="不能是单个字符串"):
        _compile(approved="simulation")


def test_stored_dag_drift_is_an_integrity_incident() -> None:
    good = _version(FULL, edges=FULL_EDGES)

    # DAG 摘要被改写
    with pytest.raises(ArtifactIntegrityError, match="摘要不一致"):
        compile_published_workflow(
            version=replace(good, dag_checksum="sha256:" + "0" * 64), pin=_pin(),
            profile="verilator-default", profile_version=1, approved_stages=APPROVED,
        )
    # 分批顺序与重编译结果不一致（存储行与图正文脱节）
    flipped = [list(batch) for batch in ([key] for key in reversed(good.stage_ids))]
    with pytest.raises(ArtifactIntegrityError, match="分批顺序"):
        compile_published_workflow(
            version=replace(good, dag_document={"batches": flipped}), pin=_pin(),
            profile="verilator-default", profile_version=1, approved_stages=APPROVED,
        )
    # 存储行含重复节点（图正文可以合法，但分批被写环了）
    dup = [list(batch) for batch in ([key] for key in good.stage_ids)]
    dup[0].append(dup[0][0])
    with pytest.raises(ArtifactIntegrityError, match="重复节点"):
        compile_published_workflow(
            version=replace(good, dag_document={"batches": dup}), pin=_pin(),
            profile="verilator-default", profile_version=1, approved_stages=APPROVED,
        )
    # 存储行没有分批结果
    with pytest.raises(ArtifactIntegrityError, match="分批结果"):
        compile_published_workflow(
            version=replace(good, dag_document={"compiler_version": COMPILER_VERSION}), pin=_pin(),
            profile="verilator-default", profile_version=1, approved_stages=APPROVED,
        )


def test_graph_that_is_no_longer_valid_is_an_integrity_incident() -> None:
    # 只有 formal、没有仿真：图校验在 compile 阶段就会拒绝，不能编出一个「无证据」的阶段图。
    graph = _graph(("formal",))
    version = _raw_version(graph, batches=[["formal"]], dag_checksum="sha256:" + "1" * 64)
    with pytest.raises(ArtifactIntegrityError, match="不再合法"):
        compile_published_workflow(
            version=version, pin=_pin(), profile="verilator-default", profile_version=1,
            approved_stages=APPROVED,
        )


def test_require_published_stage_matches_stored_shape() -> None:
    plan = _compile()
    stored = {stage.stage_id: stage for stage in plan.workflow.stages}
    assert require_published_stage(stored["formal"], plan).recipe == "default"

    tampered = stored["formal"].model_copy(update={"max_attempts": 4})
    with pytest.raises(ArtifactIntegrityError, match="合同不一致"):
        require_published_stage(tampered, plan)

    extra = stored["formal"].model_copy(update={"outputs": (
        *stored["formal"].outputs, Port(name="extra_out", artifact_type="sby-status"),
    )})
    with pytest.raises(ArtifactIntegrityError, match="合同不一致"):
        require_published_stage(extra, plan)

    renamed = stored["netlist"].model_copy(update={"inputs": (
        Port(name="legacy", artifact_type="yosys-netlist"),
    )})
    with pytest.raises(ArtifactIntegrityError, match="合同不一致"):
        require_published_stage(renamed, plan)


def test_contract_lookup_rejects_foreign_stage() -> None:
    plan = _compile()
    with pytest.raises(ArtifactIntegrityError, match="不在已发布工作流"):
        plan.contract("agent_debug")


def test_stage_contract_helpers() -> None:
    ambiguous = StageContract(
        stage_id="x", node_id="x", kind=StageKind.SIMULATION, backend="local", recipe="default",
        provider_id=None, provider_version_id=None,
        parser="cocotb-results-xml",
        inputs=(("a", "cocotb-results"), ("b", "cocotb-results")),
        outputs=(("p", "cocotb-results"), ("q", "coverage-report")),
        max_attempts=1,
    )
    assert ambiguous.input_name("cocotb-results") is None
    with pytest.raises(ConflictError, match="只有一个原生输出端口"):
        ambiguous.output()


def test_parser_ids_come_from_the_catalogue() -> None:
    plan = _compile()
    by_stage = {plan.contract(key).kind: plan.contract(key).parser for key in plan.stage_ids}
    assert by_stage == {
        StageKind.LINT: "verilator-lint-report",
        StageKind.SIMULATION: "cocotb-results-xml",
        StageKind.FORMAL: "sby-native-status",
        StageKind.SYNTHESIS: "yosys-synthesis-report",
        StageKind.NETLIST: "netlistsvg-render",
    }
    assert set(plan.parsers()) == set(by_stage.values())
    assert plan.simulator_profile_version_id is None


def test_parser_that_only_covers_the_registered_design_refuses_another_top() -> None:
    # formal 的原生 parser 读 examples/fifo/formal/fifo_sva.sv：换 top 就不是同一件事。
    with pytest.raises(ConflictError, match="只覆盖登记设计") as exc:
        _compile(kinds=("simulation", "formal"),
                 edges=({"source": "simulation", "from": "results",
                         "target": "formal", "to": "sim"},),
                 approved=("simulation", "formal"),
                 pin=_pin(top_module="uart", providers=[
                     {"stage": "simulation", "backend": "local", "recipe": "default"},
                     {"stage": "formal", "backend": "local", "recipe": "default"}]))
    assert "uart" in str(exc.value)


def test_design_generic_stages_accept_an_imported_top() -> None:
    plan = _compile(kinds=("simulation", "synthesis"), edges=(), approved=("simulation", "synthesis"),
                    pin=_pin(top_module="uart", providers=[
                        {"stage": "simulation", "backend": "local", "recipe": "default"},
                        {"stage": "synthesis", "backend": "local", "recipe": "default"}]))
    assert plan.top_module == "uart"
    assert plan.contract("synthesis").parser == "yosys-synthesis-report"


def test_run_level_frozen_pin_compiles_to_the_same_plan() -> None:
    pin = _pin(simulator_profile_version_id=PVER)
    first = _compile(pin=pin)
    frozen = _run_pin(first, pin)
    second = compile_published_workflow(
        version=_version(FULL, edges=FULL_EDGES), pin=frozen,
        profile="verilator-default", profile_version=3, approved_stages=APPROVED,
    )
    assert second.plan_sha256 == first.plan_sha256
    assert second.simulator_profile_version_id == PVER
    assert second.plan_sha256 != _compile(pin=pin.model_copy(update={
        "simulator_profile_version_id": "9" * 32})).plan_sha256


def test_unbound_run_pin_cannot_be_compiled() -> None:
    frozen = _run_pin(_compile(pin=_pin()), _pin(), reason="legacy_job_entry")
    with pytest.raises(ConflictError, match="没有镜像 Plan"):
        compile_published_workflow(
            version=_version(FULL, edges=FULL_EDGES), pin=frozen,
            profile="verilator-default", profile_version=3, approved_stages=APPROVED,
        )


def test_plan_without_a_pinned_workflow_version_is_refused() -> None:
    with pytest.raises(ConflictError, match="没有绑定已发布工作流版本"):
        _compile(pin=_pin(workflow_version_id=None))


def test_version_must_be_the_one_the_pin_bound() -> None:
    good = _version(FULL, edges=FULL_EDGES)
    other = replace(good, workflow_version_id="9" * 32)
    with pytest.raises(ArtifactIntegrityError, match="不是同一个"):
        compile_published_workflow(
            version=other, pin=_pin(), profile="verilator-default", profile_version=1,
            approved_stages=APPROVED,
        )
