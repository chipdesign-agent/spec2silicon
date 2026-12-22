"""物理优化确定性图；State只携带会话/Artifact引用，不承载RTL或日志。"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.verification.physical_optimization_models import Session


class OptimizationState(TypedDict):
    session: Session
    pending: bool


def build_optimization_graph(*, analyzing: bool, actions: dict[str, Callable]):
    graph = StateGraph(OptimizationState)
    names = (
        ("collect", "audit", "propose", "validate")
        if analyzing
        else ("preflight", "derive_verify", "orfs", "evaluate", "recap")
    )
    for name in names:
        graph.add_node(name, actions[name])
    graph.add_edge(START, names[0])
    for index, name in enumerate(names):
        target = names[index + 1] if index + 1 < len(names) else END
        graph.add_conditional_edges(
            name, lambda state, dest=target: END if state["pending"] else dest, {END: END, target: target}
        )
    return graph.compile()
