"""LangGraph 工作流层（Phase 3）。

对外只暴露三样东西：依赖容器 :class:`WorkflowDeps`、图组装 :func:`build_main_graph`
与运行入口 :func:`run_workflow`。节点、路由属于实现细节。
"""

from __future__ import annotations

from app.graph.deps import WorkflowDeps
from app.graph.main import (
    DEFAULT_RECURSION_LIMIT,
    WorkflowResult,
    build_debug_subgraph,
    build_design_subgraph,
    build_main_graph,
    build_verification_subgraph,
    run_workflow,
)

__all__ = [
    "DEFAULT_RECURSION_LIMIT",
    "WorkflowDeps",
    "WorkflowResult",
    "build_debug_subgraph",
    "build_design_subgraph",
    "build_main_graph",
    "build_verification_subgraph",
    "run_workflow",
]