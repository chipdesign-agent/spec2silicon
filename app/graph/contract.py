"""节点契约守卫（Phase 3.5 A）。

背景：LangGraph 对"节点返回了 State 未声明的键"是**静默丢弃**的，子图作为节点
回传给父图时同理。Phase 3 因此连踩三次同类缺陷：

1. ``MainState`` 缺 ``failure_kind`` → verify 的失败分类丢失；
2. ``MainState`` 缺 ``debug_next_action`` → debug 的决策丢失，永远不 retry；
3. ``VerificationState`` 缺 ``lint`` → verify 子图永远短路，golden 也判失败。

本模块把这条隐式约定变成显式守卫：

* 每个节点都经 :func:`checked_node` 包装，返回键必须落在**该节点声明的 State**
  里，否则抛 :class:`~app.errors.StateContractError`（不再静默丢弃）；
* :data:`NODE_SPECS` 是唯一的节点注册表：图构建与测试都读它，
  新增节点忘了登记（=忘了加守卫）会让测试直接失败；
* :data:`SUBGRAPH_SCHEMAS` 声明子图 State，用于校验"子图输出通道 ⊆ 父图 State"。

注意这里是**契约检查**，不是安全边界：它只防"自己写错字段名"。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from app.errors import StateContractError
from app.graph.deps import WorkflowDeps
from app.graph.nodes import (
    make_clarify_node,
    make_debug_collect_node,
    make_debug_propose_node,
    make_design_node,
    make_finalize_node,
    make_lint_node,
    make_prepare_node,
    make_simulate_node,
    make_spec_node,
)
from app.state.main import MainState
from app.state.subgraphs import DebugState, RTLDesignState, VerificationState

#: 节点函数：读 State 映射，返回"要更新的字段"
NodeFn = Callable[[Mapping[str, Any]], dict[str, Any]]

#: 节点工厂：依赖容器 + 节点标签（用于 history / 错误记录）→ 节点函数
NodeFactory = Callable[[WorkflowDeps, str], NodeFn]


def declared_keys(schema: type) -> frozenset[str]:
    """取 TypedDict 声明的键集合；没有类型注解的"State"直接拒绝。"""
    annotations = getattr(schema, "__annotations__", None)
    if not isinstance(annotations, dict) or not annotations:
        raise StateContractError(
            "节点声明的 State 必须是带类型注解的 TypedDict",
            schema=getattr(schema, "__name__", str(schema)),
        )
    return frozenset(annotations)


def checked_node(label: str, schema: type, fn: NodeFn) -> NodeFn:
    """包装节点：返回键必须 ⊆ ``schema`` 声明的键，否则抛 ``StateContractError``。"""
    declared = declared_keys(schema)

    def guarded(state: Mapping[str, Any]) -> dict[str, Any]:
        update = fn(state)
        if not isinstance(update, dict):
            raise StateContractError(
                "节点必须返回 dict（只返回要更新的字段）",
                node=label,
                got=type(update).__name__,
            )
        unknown = sorted(set(update) - declared)
        if unknown:
            raise StateContractError(
                f"节点 {label} 返回了 State 未声明的字段（LangGraph 会静默丢弃）",
                node=label,
                unknown=unknown,
                declared=sorted(declared),
            )
        return update

    guarded.__name__ = getattr(fn, "__name__", "node")
    guarded.__node_label__ = label
    guarded.__declared_schema__ = schema
    guarded.__declared_keys__ = declared
    guarded.__unchecked__ = fn
    return guarded


@dataclass(frozen=True)
class NodeSpec:
    """一个叶子节点在图里的登记项（子图本身不是叶子节点，见 ``SUBGRAPH_SCHEMAS``）。"""

    graph: str
    node: str
    schema: type
    build: NodeFactory

    @property
    def label(self) -> str:
        """审计标签：主图节点名即标签，子图节点加前缀（``design.emit``）。"""
        return self.node if self.graph == "main" else f"{self.graph}.{self.node}"


def _plain(factory: Callable[[WorkflowDeps], NodeFn]) -> NodeFactory:
    """把"只吃 deps"的工厂适配成统一签名（忽略 label）。"""

    def build(deps: WorkflowDeps, label: str) -> NodeFn:
        del label
        return factory(deps)

    return build


def _lint(deps: WorkflowDeps, label: str) -> NodeFn:
    return make_lint_node(deps, node_name=label)


#: 全部叶子节点（主图 3 个 + design 2 个 + verify 3 个 + debug 2 个 = 10 个）
NODE_SPECS: tuple[NodeSpec, ...] = (
    NodeSpec("main", "spec", MainState, _plain(make_spec_node)),
    NodeSpec("main", "clarify", MainState, _plain(make_clarify_node)),
    NodeSpec("main", "finalize", MainState, _plain(make_finalize_node)),
    NodeSpec("design", "emit", RTLDesignState, _plain(make_design_node)),
    NodeSpec("design", "lint", RTLDesignState, _lint),
    NodeSpec("verify", "prepare", VerificationState, _plain(make_prepare_node)),
    NodeSpec("verify", "lint", VerificationState, _lint),
    NodeSpec("verify", "simulate", VerificationState, _plain(make_simulate_node)),
    NodeSpec("debug", "collect", DebugState, _plain(make_debug_collect_node)),
    NodeSpec("debug", "propose", DebugState, _plain(make_debug_propose_node)),
)

#: 子图 State：子图作为父图节点时，这些键必须都能被父图 State 接住
SUBGRAPH_SCHEMAS: dict[str, type] = {
    "design": RTLDesignState,
    "verify": VerificationState,
    "debug": DebugState,
}

#: 主图里除叶子节点之外、作为节点出现的子图名
SUBGRAPH_NODE_NAMES: tuple[str, ...] = tuple(SUBGRAPH_SCHEMAS)


def build_nodes(deps: WorkflowDeps, *, graph: str | None = None) -> dict[str, NodeFn]:
    """按注册表构建（已加守卫的）节点，键为 :attr:`NodeSpec.label`。"""
    nodes: dict[str, NodeFn] = {}
    for spec in NODE_SPECS:
        if graph is not None and spec.graph != graph:
            continue
        nodes[spec.label] = checked_node(spec.label, spec.schema, spec.build(deps, spec.label))
    return nodes