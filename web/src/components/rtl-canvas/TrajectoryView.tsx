/**
 * 轨迹视图：run → attempt → stage；历史失败保留。
 *
 * ``execution_status`` 与 ``modified`` 分开渲染：编辑过的旧失败仍是 failed。
 */
import type {
  CanvasStageNodeV3,
  CanvasToolBadgeV3,
  CanvasTrajectoryEdgeV3,
} from "../../api/enterprise";
import { executionLabel, executionTone, stageLabel, trajectoryLanes } from "../../lib/canvas";
import { CanvasToolBadge } from "./CanvasToolBadge";

interface TrajectoryViewProps {
  nodes: readonly CanvasStageNodeV3[];
  edges: readonly CanvasTrajectoryEdgeV3[];
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string) => void;
  /** 可选：覆盖工具徽章文案（默认沿用企业层措辞）。 */
  toolLabel?: (tool: CanvasToolBadgeV3) => string;
}

export function TrajectoryView({
  nodes,
  edges,
  selectedNodeId,
  onSelectNode,
  toolLabel,
}: TrajectoryViewProps) {
  const lanes = trajectoryLanes(nodes);

  if (lanes.length === 0) {
    return <p className="muted">No stage executions recorded for this run.</p>;
  }

  return (
    <div className="canvas-trajectory">
      {lanes.map((lane) => (
        <div key={lane.stage} className="canvas-lane">
          <h3>{stageLabel(lane.stage)}</h3>
          <ul className="canvas-node-list">
            {lane.attempts.map((node) => (
              <li key={node.node_id}>
                <button
                  type="button"
                  className={`canvas-node${node.node_id === selectedNodeId ? " is-selected" : ""}`}
                  onClick={() => onSelectNode(node.node_id)}
                  title={node.note || node.node_id}
                >
                  <span className="mono">{node.node_id}</span>
                  <span className={`badge badge-${executionTone(node.execution_status)}`}>
                    {executionLabel(node.execution_status)}
                  </span>
                  {node.modified ? <span className="badge badge-warn">modified</span> : null}
                  <CanvasToolBadge tool={node.tool} label={toolLabel?.(node.tool)} />
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}

      {edges.length > 0 ? (
        <div>
          <h3>Repairs & retries</h3>
          <ul className="canvas-edge-list">
            {edges.map((edge) => (
              <li key={edge.edge_id} className="muted">
                <span className="mono">
                  {edge.source_node} → {edge.target_node}
                </span>{" "}
                · {edge.kind}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
