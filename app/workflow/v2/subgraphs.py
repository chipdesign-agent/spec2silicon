"""v2 三个子图：设计（design→lint）、验证（visible→hidden）、修复（gate→patch）。

子图共用一个 :class:`WorkflowStateV2`，因此子图节点返回的字段会经父图的 reducer 合并；
``debug`` 子图里 gate 与 patch **互斥执行**，不会对同一 ``(stage, attempt)`` 写两条历史。
"""
from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.workflow.v2 import routing
from app.workflow.v2.nodes import (
    make_debug_gate_node,
    make_debug_patch_node,
    make_design_node,
    make_hidden_node,
    make_lint_node,
    make_visible_node,
)
from app.workflow.v2.services import WorkflowServicesV2
from app.workflow.v2.state import WorkflowStateV2


def build_design_subgraph(services: WorkflowServicesV2) -> Any:
    graph = StateGraph(WorkflowStateV2)
    graph.add_node("design", make_design_node(services))
    graph.add_node("lint", make_lint_node(services))
    graph.add_edge(START, "design")
    graph.add_conditional_edges(
        "design", routing.route_design_to_lint, {"lint": "lint", "end": END}
    )
    graph.add_edge("lint", END)
    return graph.compile()


def build_verification_subgraph(services: WorkflowServicesV2) -> Any:
    graph = StateGraph(WorkflowStateV2)
    graph.add_node("visible", make_visible_node(services))
    graph.add_node("hidden", make_hidden_node(services))
    graph.add_edge(START, "visible")
    graph.add_conditional_edges(
        "visible", routing.route_visible_to_hidden, {"hidden": "hidden", "end": END}
    )
    graph.add_edge("hidden", END)
    return graph.compile()


def build_debug_subgraph(services: WorkflowServicesV2) -> Any:
    graph = StateGraph(WorkflowStateV2)
    graph.add_node("gate", make_debug_gate_node(services))
    graph.add_node("patch", make_debug_patch_node(services))
    graph.add_edge(START, "gate")
    graph.add_conditional_edges("gate", routing.route_gate_to_patch, {"patch": "patch", "end": END})
    graph.add_edge("patch", END)
    return graph.compile()
