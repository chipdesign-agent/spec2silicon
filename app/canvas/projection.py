"""Canvas 双视图投影（F 批，纯函数，不做 IO）。

结构视图：

* 端口/方向/位宽、时钟与复位**声明**只来自已校验的 ``DesignSpec``；
* 子模块、域与连线只来自 ``ToolTopology``（已批准 parser 的输出）；
* 缺 parser 时仍是 ``declared_only`` / ``unsupported``，不按信号名补拓扑。

轨迹视图：

* 按 ``stage -> attempt`` 投影全部历史，不合并掉失败轮次；
* ``execution_status`` 由阶段结论映射，``modified`` 是独立变更标签；
* 未执行阶段显示 idle，工具徽章不会显示"通过"。
"""

from __future__ import annotations

from collections.abc import Iterable

from app.canvas.models import (
    EDA_STAGES,
    STAGE_ORDER,
    CanvasProjection,
    RunSnapshot,
    SourceKind,
    StageNodeView,
    StageSnapshot,
    StructuralEdge,
    StructuralNode,
    StructureStatus,
    ToolBadgeView,
    ToolTopology,
    TrajectoryEdge,
)
from app.models.specification import DesignSpec

#: 阶段结论 -> Canvas 投影状态。未列出的值保持 unknown，不猜测。
EXECUTION_STATUS: dict[str, str] = {
    "PASSED": "passed",
    "FAILED": "failed",
    "TIMEOUT": "timeout",
    "BLOCKED": "blocked",
    "NOT_INSTALLED": "not_installed",
    "LICENSE_UNAVAILABLE": "license_unavailable",
    "UNSUPPORTED": "unsupported",
    "ERROR": "error",
    "INTERRUPTED": "interrupted",
    "PENDING": "queued",
    "RUNNING": "running",
}

TOPOLOGY_UNKNOWN_NOTE = (
    "未提供已批准 elaboration/netlist parser 结果，子模块与连线保持 unknown；"
    "不按信号名推断拓扑"
)
TOPOLOGY_UNSUPPORTED_NOTE = (
    "缺少可用的结构 parser（UNSUPPORTED）：仅展示已登记接口，拓扑未知"
)


def _stage_rank(stage: str) -> int:
    try:
        return STAGE_ORDER.index(stage)
    except ValueError:
        return len(STAGE_ORDER)


def project_structure(
    spec: DesignSpec,
    *,
    topology: ToolTopology | None = None,
    topology_status: str = "unknown",
) -> CanvasProjection:
    """投影结构视图；``topology`` 必须来自已批准 parser，否则只展示声明。"""

    if topology_status not in {"unknown", "unsupported"}:
        raise ValueError("topology_status 只接受 unknown/unsupported")
    nodes: list[StructuralNode] = [
        StructuralNode(
            node_id="design",
            label=spec.title,
            kind="design",
            source=SourceKind.DECLARED,
            note="已校验 Specification",
        )
    ]
    for port in spec.ports:
        nodes.append(
            StructuralNode(
                node_id=f"port.{port.name}",
                label=port.name,
                kind="port",
                source=SourceKind.DECLARED,
                direction=port.direction,
                width=port.width,
                note=port.description,
            )
        )

    if topology is None:
        status = (
            StructureStatus.UNSUPPORTED
            if topology_status == "unsupported"
            else StructureStatus.DECLARED_ONLY
        )
        return CanvasProjection(
            design=spec.design,
            specification_digest=spec.digest(),
            structure_status=status,
            structure_source=SourceKind.DECLARED,
            nodes=tuple(nodes),
            clocking=spec.clocking,
            reset_strategy=spec.reset_strategy,
            notes=(
                TOPOLOGY_UNSUPPORTED_NOTE if status is StructureStatus.UNSUPPORTED
                else TOPOLOGY_UNKNOWN_NOTE,
                "已登记接口可以浏览，但连线与子模块尚未由工具证实",
            ),
        )

    if topology.design != spec.design:
        raise ValueError("拓扑提取结果与 Specification 设计不一致")
    node_ids = {node.node_id for node in nodes}
    for instance in topology.instances:
        node_id = f"inst.{instance.instance_id}"
        if node_id in node_ids:
            raise ValueError(f"实例 id 重复: {instance.instance_id}")
        node_ids.add(node_id)
        nodes.append(
            StructuralNode(
                node_id=node_id,
                label=instance.instance_id,
                kind="instance",
                source=SourceKind.TOOL,
                note=instance.module,
            )
        )

    edges: list[StructuralEdge] = []
    for connection in topology.connections:
        source = _resolve_topology_ref(connection.source_ref, node_ids)
        target = _resolve_topology_ref(connection.target_ref, node_ids)
        edges.append(
            StructuralEdge(
                edge_id=f"conn.{connection.connection_id}",
                source_node=source,
                target_node=target,
                label=connection.signal,
                source=SourceKind.TOOL,
            )
        )
    version = topology.parser_version or "unknown"
    return CanvasProjection(
        design=spec.design,
        specification_digest=spec.digest(),
        structure_status=StructureStatus.VERIFIED,
        structure_source=SourceKind.TOOL,
        topology_parser=topology.parser,
        topology_version=version,
        nodes=tuple(nodes),
        edges=tuple(edges),
        clocking=spec.clocking,
        reset_strategy=spec.reset_strategy,
        notes=(
            f"结构拓扑来自 {topology.parser}@{version} 的提取结果",
            "文本声明与连线存在不能证明 CDC 或功能正确性",
        ),
    )


def _resolve_topology_ref(ref: str, node_ids: set[str]) -> str:
    if ref in node_ids:
        return ref
    for prefix in ("port.", "inst."):
        candidate = f"{prefix}{ref}"
        if candidate in node_ids:
            return candidate
    raise ValueError(f"连线端点不在已投影节点内: {ref}")


def _tool_badge(stage: StageSnapshot | None) -> ToolBadgeView:
    if stage is None:
        return ToolBadgeView(state="unbound", note="阶段尚未执行；不显示通过")
    executed = bool(stage.artifacts) or stage.has_eda_evidence or bool(stage.source_locations)
    if not executed:
        return ToolBadgeView(
            state="unbound",
            note="报告没有该阶段的工具产物或证据；不显示通过",
        )
    return ToolBadgeView(
        state="executed",
        note="报告不含工具绑定快照；adapter/生态来源保持 unknown",
    )


def _node(
    *,
    stage: str,
    attempt: int,
    source: StageSnapshot | None,
    graph_revision: str,
    modified: bool,
) -> StageNodeView:
    if source is None:
        return StageNodeView(
            node_id=f"{stage}.{attempt}",
            stage=stage,
            attempt=attempt,
            execution_status="idle",
            modified=modified,
            graph_revision=graph_revision,
            tool=ToolBadgeView(state="unbound", note="阶段尚未执行；不显示通过"),
            note="该阶段没有执行记录（可能被前置阶段阻断）",
        )
    status = EXECUTION_STATUS.get(source.status, "unknown")
    return StageNodeView(
        node_id=f"{stage}.{attempt}",
        stage=stage,
        attempt=attempt,
        execution_status=status,  # type: ignore[arg-type]
        modified=modified,
        graph_revision=graph_revision,
        bundle_digest=source.bundle_digest,
        rtl_checksum=source.rtl_checksum,
        reason_code=source.reason_code,
        artifacts=source.artifacts,
        evidence=tuple(location.evidence for location in source.source_locations),
        source_locations=source.source_locations,
        tool=_tool_badge(source),
        note="",
    )


def project_trajectory(
    snapshot: RunSnapshot,
    *,
    graph_revision: str,
    modified_nodes: Iterable[str] = (),
) -> tuple[StageNodeView, ...]:
    """按 stage/attempt 投影轨迹；未执行的 required 阶段补 idle 节点。"""

    modified = set(modified_nodes)
    seen: set[tuple[str, int]] = set()
    nodes: list[StageNodeView] = []
    for item in snapshot.stages:
        key = (item.stage, item.attempt)
        if key in seen:
            continue
        seen.add(key)
        nodes.append(
            _node(
                stage=item.stage,
                attempt=item.attempt,
                source=item,
                graph_revision=graph_revision,
                modified=item.stage + f".{item.attempt}" in modified,
            )
        )
    present = {stage for stage, _ in seen}
    for stage in snapshot.required_stages:
        if stage in present:
            continue
        nodes.append(
            _node(
                stage=stage,
                attempt=0,
                source=None,
                graph_revision=graph_revision,
                modified=stage + ".0" in modified,
            )
        )
    nodes.sort(key=lambda node: (_stage_rank(node.stage), node.attempt))
    return tuple(nodes)


def trajectory_edges(nodes: Iterable[StageNodeView]) -> tuple[TrajectoryEdge, ...]:
    """修复分支：同阶段重试与"验证失败 -> 下一次设计"。"""

    ordered = list(nodes)
    edges: dict[str, TrajectoryEdge] = {}
    by_stage: dict[str, list[StageNodeView]] = {}
    for node in ordered:
        by_stage.setdefault(node.stage, []).append(node)
    for stage, items in by_stage.items():
        items.sort(key=lambda node: node.attempt)
        for before, after in zip(items, items[1:], strict=False):
            if before.attempt == 0 or after.attempt == 0:
                continue
            edge_id = f"retry.{stage}.{before.attempt}.{after.attempt}"
            edges[edge_id] = TrajectoryEdge(
                edge_id=edge_id,
                source_node=before.node_id,
                target_node=after.node_id,
                kind="retry",
            )
    design_attempts = {
        node.attempt for node in ordered if node.stage == "design" and node.attempt > 0
    }
    for node in ordered:
        if node.stage not in {"visible", "hidden", "lint"}:
            continue
        if node.execution_status != "failed":
            continue
        target = f"design.{node.attempt + 1}"
        if node.attempt + 1 not in design_attempts:
            continue
        edge_id = f"repair.{node.node_id}.{node.attempt + 1}"
        edges[edge_id] = TrajectoryEdge(
            edge_id=edge_id,
            source_node=node.node_id,
            target_node=target,
            kind="repair",
        )
    return tuple(edges.values())


def eda_stage_names() -> tuple[str, ...]:
    """工具证据阶段固定顺序；供路由与前端排序共用。"""

    return EDA_STAGES


__all__ = [
    "EXECUTION_STATUS",
    "TOPOLOGY_UNKNOWN_NOTE",
    "TOPOLOGY_UNSUPPORTED_NOTE",
    "eda_stage_names",
    "project_structure",
    "project_trajectory",
    "trajectory_edges",
]
