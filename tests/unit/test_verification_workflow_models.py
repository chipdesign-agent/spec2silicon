"""``verification-workflow@1`` 的图校验与确定性编译。

关注点不是「能不能构造」，而是方案 §3.1/§3.4/§5.3 的三条承诺：
半成品草稿必须存得下来；发布必须拦得住非法图；客户端注入不了可执行语义。
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.verification.workflow_models import (
    MAX_NODES,
    NODE_SPECS,
    ControlEdge,
    ControlTrigger,
    DataEdge,
    GraphInvalid,
    Position,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    capability_catalogue,
    graph_from_json,
)


def _node(
    node_id: str,
    kind: WorkflowNodeKind,
    *,
    config: dict[str, object] | None = None,
    position: Position | None = None,
) -> WorkflowNode:
    return WorkflowNode.model_validate({
        "id": node_id,
        "kind": kind.value,
        "config": config or {},
        "position": None if position is None else {"x": position.x, "y": position.y},
    })


def _data(source: str, port: str, target: str, to: str) -> DataEdge:
    return DataEdge.model_validate({"source": source, "from": port, "target": target, "to": to})


def full_chain() -> WorkflowGraph:
    """lint → sim →（formal / coverage / mutation / debug）→ patch → 再验证。"""
    nodes = (
        _node("lint", WorkflowNodeKind.LINT),
        _node("sim", WorkflowNodeKind.SIMULATION, config={"top_module": "counter", "timeout_s": 600}),
        _node("formal", WorkflowNodeKind.FORMAL, config={"mode": "prove", "depth": 16}),
        _node("cov", WorkflowNodeKind.COVERAGE, config={"threshold": 80}),
        _node("mut", WorkflowNodeKind.MUTATION, config={"limit": 50}),
        _node("dbg", WorkflowNodeKind.AGENT_DEBUG, config={"max_generations": 2}),
        _node("patch", WorkflowNodeKind.RTL_PATCH),
        _node("reverify", WorkflowNodeKind.REVERIFICATION),
    )
    data_edges = tuple(
        _data("sim", "results", target, "sim") for target in ("formal", "cov", "mut", "dbg")
    ) + (
        _data("dbg", "proposal", "patch", "proposal"),
        _data("patch", "revision", "reverify", "revision"),
    )
    control_edges = (
        ControlEdge(source="lint", target="sim"),
        ControlEdge(source="sim", target="dbg", trigger=ControlTrigger.ON_FAILURE),
        ControlEdge(source="patch", target="reverify"),
    )
    return WorkflowGraph(nodes=nodes, data_edges=data_edges, control_edges=control_edges)


def codes(graph: WorkflowGraph) -> set[str]:
    return {item.code for item in graph.validate()}


# ------------------------------------------------------------------ catalogue


def test_catalogue_describes_every_node_kind() -> None:
    entries = capability_catalogue()
    assert len(entries) == len(WorkflowNodeKind) == len(NODE_SPECS)
    assert {entry["kind"] for entry in entries} == {kind.value for kind in WorkflowNodeKind}
    for entry in entries:
        assert entry["display"]
        assert isinstance(entry["config_schema"], dict)
        assert all(port["artifact_type"] for port in [*entry["inputs"], *entry["outputs"]])
        assert all({"port", "artifact_type"} == set(port) for port in entry["outputs"])
        assert all({"port", "artifact_type", "required"} == set(port) for port in entry["inputs"])
    by_kind = {entry["kind"]: entry for entry in entries}
    # 形式/覆盖率/变体必须显式声明「不得脱离仿真证据」，这是红线 9 的模型化。
    for kind in ("formal", "coverage", "mutation", "agent_debug", "reverification"):
        assert by_kind[kind]["requires_simulation_evidence"] is True
    assert by_kind["rtl_patch"]["requires_approval"] is True
    assert by_kind["analysis"]["execution_stage"] is None


# ------------------------------------------------------------- 合法链与确定性


def test_full_chain_compiles_deterministically() -> None:
    graph = full_chain()
    assert graph.errors() == ()
    assert graph.is_valid()
    first = graph.compile()
    second = graph.compile()
    assert first.batches == second.batches
    assert first.dag_checksum == second.dag_checksum
    assert first.compiler_version == second.compiler_version == 1
    flat = [node_id for batch in first.batches for node_id in batch]
    assert sorted(flat) == sorted(node.node_id for node in graph.nodes)
    # 同一批内按名称排序，跨批只由依赖决定，与插入顺序无关。
    assert all(sorted(batch) == list(batch) for batch in first.batches)
    position = {node_id: index for index, batch in enumerate(first.batches) for node_id in batch}
    assert position["lint"] < position["sim"] < position["dbg"] < position["patch"] < position["reverify"]
    assert first.node_kinds()["sim"] == "simulation"
    assert '"compiler_version":1' in first.to_json()


def test_reordering_nodes_keeps_semantic_checksum_but_moves_document_checksum() -> None:
    graph = full_chain()
    reshuffled = WorkflowGraph(
        nodes=tuple(reversed(graph.nodes)),
        data_edges=graph.data_edges,
        control_edges=graph.control_edges,
    )
    assert reshuffled.semantic_checksum == graph.semantic_checksum
    assert reshuffled.compile().dag_checksum == graph.compile().dag_checksum

    moved = WorkflowGraph(
        nodes=tuple(
            node.model_copy(update={"position": Position(x=index * 40, y=0)})
            for index, node in enumerate(graph.nodes)
        ),
        data_edges=graph.data_edges,
        control_edges=graph.control_edges,
    )
    # 拖动画布只改文档摘要：已发布版本按语义摘要判等，布局改动不得污染它。
    assert moved.checksum != graph.checksum
    assert moved.semantic_checksum == graph.semantic_checksum


def test_json_roundtrip_normalizes_order_and_keeps_identity() -> None:
    graph = full_chain()
    restored = graph_from_json(graph.to_json())
    # 存储正文按稳定顺序规范化（摘要因此可重入），节点插入顺序不承载语义。
    assert restored.checksum == graph.checksum
    assert restored.semantic_checksum == graph.semantic_checksum
    assert {node.node_id for node in restored.nodes} == {node.node_id for node in graph.nodes}
    assert graph_from_json(restored.to_json()) == restored
    assert restored.compile().dag_checksum == graph.compile().dag_checksum


# ---------------------------------------------------------------- 结构错误码


def test_partial_draft_is_storable_and_reports_errors_without_raising() -> None:
    # 画布上刚放下一个 formal 节点还没接线：必须能存草稿，同时明确它还不合法。
    draft = WorkflowGraph(nodes=(_node("formal", WorkflowNodeKind.FORMAL),))
    assert draft.validate()
    assert "required_input_missing" in codes(draft)
    with pytest.raises(GraphInvalid) as failure:
        draft.compile()
    assert "required_input_missing" in failure.value.diagnostic_codes
    assert failure.value.errors


def test_cycle_detected_across_data_and_control_edges() -> None:
    graph = WorkflowGraph(
        nodes=(_node("sim", WorkflowNodeKind.SIMULATION), _node("patch", WorkflowNodeKind.RTL_PATCH),
               _node("dbg", WorkflowNodeKind.AGENT_DEBUG)),
        data_edges=(_data("dbg", "proposal", "patch", "proposal"),
                    _data("patch", "revision", "dbg", "sim")),
        control_edges=(ControlEdge(source="patch", target="sim"),
                       ControlEdge(source="sim", target="dbg")),
    )
    assert "graph_cycle" in codes(graph)


def test_port_type_mismatch_and_unknown_port_and_multi_driver() -> None:
    base = full_chain()
    mismatched = WorkflowGraph(
        nodes=base.nodes,
        data_edges=tuple(
            _data("lint", "lint", "formal", "sim") if (edge.source, edge.target) == ("sim", "formal")
            else edge for edge in base.data_edges
        ),
        control_edges=base.control_edges,
    )
    assert "data_edge_type_mismatch" in codes(mismatched)

    unknown_port = WorkflowGraph(
        nodes=(_node("sim", WorkflowNodeKind.SIMULATION), _node("formal", WorkflowNodeKind.FORMAL)),
        data_edges=(_data("sim", "results", "formal", "evidence"),),
    )
    assert "data_edge_unknown_port" in codes(unknown_port)

    doubled = WorkflowGraph(
        nodes=base.nodes,
        data_edges=(*base.data_edges, _data("reverify", "results", "cov", "sim")),
        control_edges=base.control_edges,
    )
    assert "data_edge_multi_driver" in codes(doubled)

    repeated = WorkflowGraph(
        nodes=base.nodes,
        data_edges=(*base.data_edges, _data("sim", "results", "formal", "sim")),
        control_edges=base.control_edges,
    )
    assert "data_edge_duplicate" in codes(repeated)


def test_edges_to_unknown_nodes_are_reported() -> None:
    graph = WorkflowGraph(
        nodes=(_node("sim", WorkflowNodeKind.SIMULATION),),
        data_edges=(_data("sim", "results", "ghost", "sim"),),
        control_edges=(ControlEdge(source="ghost", target="sim"),),
    )
    assert {"data_edge_unknown_node", "control_edge_unknown_node"} <= codes(graph)


def test_control_edge_duplicate_and_unsupported_trigger() -> None:
    graph = WorkflowGraph(
        nodes=(_node("lint", WorkflowNodeKind.LINT), _node("sim", WorkflowNodeKind.SIMULATION),
               _node("analysis", WorkflowNodeKind.ANALYSIS)),
        control_edges=(
            ControlEdge(source="lint", target="sim"),
            ControlEdge(source="lint", target="sim"),
            ControlEdge(source="analysis", target="sim", trigger=ControlTrigger.ON_FAILURE),
            ControlEdge(source="analysis", target="sim", trigger=ControlTrigger.ON_TERMINAL),
        ),
    )
    found = codes(graph)
    assert "control_edge_duplicate" in found
    # analysis 不产出真实判定，只有 on_failure 会被拒；on_terminal 仍可用。
    assert "control_trigger_unsupported" in found
    assert any(item.node_id == "analysis" for item in graph.validate()
               if item.code == "control_trigger_unsupported")


def test_workflow_without_simulation_node_is_rejected() -> None:
    graph = WorkflowGraph(
        nodes=(_node("lint", WorkflowNodeKind.LINT), _node("synth", WorkflowNodeKind.SYNTHESIS)),
    )
    assert "simulation_evidence_required" in codes(graph)


def test_repair_generation_budget_is_capped() -> None:
    nodes = [_node("sim", WorkflowNodeKind.SIMULATION)]
    data_edges: list[DataEdge] = []
    for index in range(4):
        nodes.append(_node(f"dbg{index}", WorkflowNodeKind.AGENT_DEBUG))
        nodes.append(_node(f"patch{index}", WorkflowNodeKind.RTL_PATCH))
        data_edges.append(_data("sim", "results", f"dbg{index}", "sim"))
        data_edges.append(_data(f"dbg{index}", "proposal", f"patch{index}", "proposal"))
    graph = WorkflowGraph(nodes=tuple(nodes), data_edges=tuple(data_edges))
    assert "repair_budget_exceeded" in codes(graph)
    assert "repair_budget_exceeded" not in codes(WorkflowGraph(
        nodes=tuple(nodes[:7]), data_edges=tuple(data_edges[:6])))


def test_invalid_node_config_becomes_per_node_diagnostic() -> None:
    graph = WorkflowGraph(
        nodes=(_node("sim", WorkflowNodeKind.SIMULATION, config={"timeout_s": 0, "seed": -5}),),
    )
    findings = [item for item in graph.validate() if item.code == "node_config_invalid"]
    assert len(findings) == 1
    assert findings[0].node_id == "sim"
    assert findings[0].field == "config"
    assert findings[0].level == "error"


# ------------------------------------------------------------- 能力告警不阻断


def test_pending_backend_and_approval_are_warnings_only() -> None:
    graph = WorkflowGraph(
        nodes=(_node("sim", WorkflowNodeKind.SIMULATION),
               _node("cov", WorkflowNodeKind.COVERAGE),
               _node("dbg", WorkflowNodeKind.AGENT_DEBUG),
               _node("patch", WorkflowNodeKind.RTL_PATCH),
               _node("backend", WorkflowNodeKind.DEMO_BACKEND)),
        data_edges=(_data("sim", "results", "cov", "sim"),
                    _data("sim", "results", "dbg", "sim"),
                    _data("dbg", "proposal", "patch", "proposal")),
    )
    # 执行链未接通的节点可以发布，但必须把「运行时报 NOT_READY」如实透出。
    assert graph.errors() == ()
    assert graph.is_valid()
    compiled = graph.compile()
    assert compiled.batches
    warnings = {item.code for item in graph.warnings()}
    assert {"orchestration_only", "backend_pending", "approval_required"} <= warnings
    assert all(item.level == "warning" for item in graph.warnings())
    assert all(item.node_id for item in graph.warnings())


# ------------------------------------------------------------------ 传输边界


def test_client_cannot_inject_executable_semantics() -> None:
    with pytest.raises(ValidationError):
        WorkflowGraph.model_validate({
            "schema": 1,
            "nodes": [{"id": "sim", "kind": "simulation", "argv": ["verilator", "--cc"]}],
        })
    with pytest.raises(ValidationError):
        WorkflowGraph.model_validate({
            "schema": 1,
            "nodes": [{"id": "sim", "kind": "simulation", "image": "evil:latest"}],
        })
    # 节点 config 是自由字典，能存进半成品草稿；但任何未知键都过不了发布校验。
    smuggled = _node("sim", WorkflowNodeKind.SIMULATION, config={"shell": "rm -rf /"})
    assert smuggled.config["shell"] == "rm -rf /"
    draft = WorkflowGraph(nodes=(smuggled,))
    assert any(item.code == "node_config_invalid" and item.level == "error"
               for item in draft.validate())
    with pytest.raises(GraphInvalid):
        draft.compile()
    with pytest.raises(ValidationError):
        WorkflowGraph(nodes=(_node("sim", WorkflowNodeKind.SIMULATION, config={"image": "evil:latest"}),),
                      mirror="registry/evil").compile()


def test_graph_bounds_are_enforced_at_construction() -> None:
    with pytest.raises(ValidationError):
        WorkflowGraph(nodes=tuple(
            _node(f"n{index}", WorkflowNodeKind.ANALYSIS) for index in range(MAX_NODES + 1)
        ))
    with pytest.raises(ValidationError):
        WorkflowGraph(nodes=())
    with pytest.raises(ValidationError):
        WorkflowGraph(nodes=(_node("a", WorkflowNodeKind.ANALYSIS),),
                      data_edges=(_data("a", "x", "a", "x"),))
    with pytest.raises(ValidationError):
        WorkflowGraph(nodes=(_node("dup", WorkflowNodeKind.ANALYSIS),
                             _node("dup", WorkflowNodeKind.LINT)))
    with pytest.raises(ValidationError):
        WorkflowGraph.model_validate({"schema": 2, "nodes": [{"id": "a", "kind": "lint"}]})


def test_node_config_size_bounded_and_graph_from_json_rejects_oversize() -> None:
    with pytest.raises(ValidationError):
        _node("sim", WorkflowNodeKind.SIMULATION, config={"blob": "x" * 9000})
    with pytest.raises(ValueError, match="安全上限"):
        graph_from_json("[" + "1," * 600_000 + "]")
