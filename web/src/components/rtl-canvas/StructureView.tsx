/**
 * 结构视图：只展示已校验 Specification 的端口声明；实例/域/连线只来自工具。
 *
 * 缺 parser 时显式写 "unknown"，不按信号名猜拓扑，也不提供可执行动作。
 */
import type { CanvasProjectionV3, CanvasStructuralNodeV3 } from "../../api/enterprise";
import {
  hasTopology,
  portsByDirection,
  structureSourceLabel,
  structureStatusLabel,
  structureStatusTone,
  type PortDirection,
} from "../../lib/canvas";

const DIRECTIONS: readonly PortDirection[] = ["input", "output", "inout"];

interface StructureViewProps {
  projection: CanvasProjectionV3;
  onSelectPort?: (node: CanvasStructuralNodeV3) => void;
}

export function StructureView({ projection, onSelectPort }: StructureViewProps) {
  const groups = portsByDirection(projection);
  const verified = projection.structure_status === "verified";

  return (
    <div className="canvas-structure">
      <div className="row">
        <span className={`badge badge-${structureStatusTone(projection.structure_status)}`}>
          {structureStatusLabel(projection.structure_status)}
        </span>
        <span className="badge badge-muted">source: {structureSourceLabel(projection.structure_source)}</span>
        {projection.topology_parser ? (
          <span className="mono">
            {projection.topology_parser}
            {projection.topology_version ? ` ${projection.topology_version}` : ""}
          </span>
        ) : null}
      </div>

      <p className="muted">
        {verified
          ? "Instances, domains and wiring come from the approved parser output."
          : "Submodules, domains and wiring: unknown — needs an approved elaboration/netlist parser. "
            + "Not inferred from signal names."}
      </p>

      <dl className="canvas-clock">
        <div>
          <dt>Clock</dt>
          <dd>{projection.clocking || "unknown"}</dd>
        </div>
        <div>
          <dt>Reset</dt>
          <dd>{projection.reset_strategy || "unknown"}</dd>
        </div>
      </dl>

      <div className="canvas-port-groups">
        {DIRECTIONS.map((direction) =>
          groups[direction].length === 0 ? null : (
            <div key={direction} className="canvas-port-group">
              <h3>{direction}</h3>
              <ul className="canvas-port-list">
                {groups[direction].map((node) => (
                  <li key={node.node_id}>
                    <button
                      type="button"
                      className="canvas-port"
                      onClick={() => onSelectPort?.(node)}
                      disabled={!onSelectPort}
                      title={node.note || node.source}
                    >
                      <span className="mono">{node.label}</span>
                      <span className="badge badge-muted">[{node.width ?? "?"}]</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ),
        )}
      </div>

      {hasTopology(projection) ? (
        <div>
          <h3>Connections</h3>
          <ul className="canvas-edge-list">
            {projection.edges.map((edge) => (
              <li key={edge.edge_id} className="muted">
                <span className="mono">
                  {edge.source_node} → {edge.target_node}
                </span>
                {edge.label ? ` · ${edge.label}` : ""} · display only
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="muted">No approved connection data. Edges are never executable.</p>
      )}

      {projection.notes.length > 0 ? (
        <ul className="canvas-notes">
          {projection.notes.map((note) => (
            <li key={note} className="muted">
              {note}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
