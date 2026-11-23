/**
 * 右侧属性面板：只编辑选中的块/连线本身。
 *
 * 改名与位宽会立刻写回草图；端口增删也会同步删除悬空连线。
 * 这里没有任何"自动修复"：宽不匹配等问题由本地检查面板列出，交给用户决定。
 */
import { useState } from "react";

import {
  findModule,
  type DesignGraph,
  type ModulePatch,
  type PortDirection,
} from "../../lib/rtlDesign";

interface InspectorPanelProps {
  graph: DesignGraph;
  selectedId: string | null;
  selectedNetId: string | null;
  onPatch: (moduleId: string, patch: ModulePatch) => void;
  onRemoveModule: (moduleId: string) => void;
  onAddPort: (
    moduleId: string,
    port: { name: string; direction: PortDirection; width: number },
  ) => void;
  onRemovePort: (moduleId: string, portId: string) => void;
  onRemoveNet: (netId: string) => void;
}

export function InspectorPanel({
  graph,
  selectedId,
  selectedNetId,
  onPatch,
  onRemoveModule,
  onAddPort,
  onRemovePort,
  onRemoveNet,
}: InspectorPanelProps) {
  const module = selectedId === null ? null : findModule(graph, selectedId);
  const net = selectedNetId === null
    ? null
    : graph.nets.find((item) => item.id === selectedNetId) ?? null;

  const [portName, setPortName] = useState("");
  const [portDirection, setPortDirection] = useState<PortDirection>("input");
  const [portWidth, setPortWidth] = useState("1");

  if (module !== null) {
    return (
      <div className="designer-inspector">
        <p className="designer-section-title">Selected block</p>
        <label className="field">
          <span>Name</span>
          <input
            value={module.name}
            onChange={(event) => onPatch(module.id, { name: event.target.value })}
          />
        </label>
        <div className="row">
          <label className="field">
            <span>Data width</span>
            <input
              type="number"
              min={1}
              max={1024}
              value={module.width}
              onChange={(event) => onPatch(module.id, { width: Number(event.target.value) })}
            />
          </label>
          {module.kind === "memory" || module.kind === "fifo" ? (
            <label className="field">
              <span>Depth</span>
              <input
                type="number"
                min={1}
                max={65536}
                value={module.depth ?? 16}
                onChange={(event) => onPatch(module.id, { depth: Number(event.target.value) })}
              />
            </label>
          ) : null}
        </div>
        <label className="field">
          <span>Note</span>
          <input
            value={module.note ?? ""}
            placeholder="what this block is responsible for"
            onChange={(event) => onPatch(module.id, { note: event.target.value })}
          />
        </label>

        <p className="designer-section-title">Ports</p>
        <table className="table compact">
          <thead>
            <tr>
              <th>Name</th>
              <th>Dir</th>
              <th>Width</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {module.ports.map((port) => (
              <tr key={port.id}>
                <td className="mono">{port.name}</td>
                <td>{port.direction}</td>
                <td>{port.width}</td>
                <td>
                  <button
                    type="button"
                    className="button small"
                    onClick={() => onRemovePort(module.id, port.id)}
                  >
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <form
          className="row designer-port-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (portName.trim() === "") {
              return;
            }
            onAddPort(module.id, {
              name: portName,
              direction: portDirection,
              width: Number(portWidth),
            });
            setPortName("");
          }}
        >
          <input
            value={portName}
            placeholder="port name"
            onChange={(event) => setPortName(event.target.value)}
          />
          <select
            value={portDirection}
            onChange={(event) => setPortDirection(event.target.value as PortDirection)}
          >
            <option value="input">input</option>
            <option value="output">output</option>
          </select>
          <input
            type="number"
            min={1}
            max={1024}
            value={portWidth}
            onChange={(event) => setPortWidth(event.target.value)}
          />
          <button type="submit" className="button">
            Add port
          </button>
        </form>

        <button
          type="button"
          className="button danger"
          onClick={() => onRemoveModule(module.id)}
        >
          Delete block
        </button>
      </div>
    );
  }

  if (net !== null) {
    return (
      <div className="designer-inspector">
        <p className="designer-section-title">Selected net</p>
        <p className="mono">
          {net.id}: {net.from_module}.{net.from_port} → {net.to_module}.{net.to_port}
        </p>
        <p className="muted">
          A net is a user drawing, not an elaborated connection. Widths are checked locally against
          the two ports.
        </p>
        <button type="button" className="button danger" onClick={() => onRemoveNet(net.id)}>
          Delete net
        </button>
      </div>
    );
  }

  return (
    <div className="designer-inspector">
      <p className="designer-section-title">Inspector</p>
      <p className="muted">
        Select a block to edit its name, width and ports; select a wire to delete it.
      </p>
    </div>
  );
}
