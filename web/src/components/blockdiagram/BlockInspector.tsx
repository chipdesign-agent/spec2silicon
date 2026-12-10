/** 检查器：块/线的属性编辑。所有改动走 editor.patchBlock 等命令，进撤销栈。 */
import { useEffect, useState } from "react";

import { childrenOf } from "../../lib/blockdiagram/doc";
import { kindLabel } from "../../lib/blockdiagram/kinds";
import type { CanvasBlock, CanvasNet } from "../../lib/blockdiagram/types";
import { clampWidth, MAX_DEPTH, MAX_NAME_CHARS } from "../../lib/rtlDesign";
import type { BlockEditor } from "./useBlockEditor";

function describePort(block: CanvasBlock | undefined, portId: string): string {
  if (block === undefined) {
    return `?${portId}`;
  }
  const port = block.ports.find((candidate) => candidate.id === portId);
  return port === undefined ? `${block.name}.?${portId}` : `${block.name}.${port.name}`;
}

function NetInspector({ net, editor }: { net: CanvasNet; editor: BlockEditor }): JSX.Element {
  return (
    <div className="blocks-inspector">
      <p className="blocks-rail-title">Net</p>
      <dl className="kv">
        <dt>Id</dt>
        <dd className="mono">{net.id}</dd>
        <dt>From</dt>
        <dd className="mono">{describePort(editor.doc.blocks[net.from.block], net.from.port)}</dd>
        <dt>To</dt>
        <dd className="mono">{describePort(editor.doc.blocks[net.to.block], net.to.port)}</dd>
        <dt>Scope</dt>
        <dd className="mono">{net.scope_id ?? "root"}</dd>
      </dl>
      <button type="button" className="button" onClick={() => editor.removeNet(net.id)}>
        Remove net
      </button>
    </div>
  );
}

function BlockInspectorForm({ block, editor }: { block: CanvasBlock; editor: BlockEditor }): JSX.Element {
  const [portName, setPortName] = useState("");
  const [portDirection, setPortDirection] = useState<"input" | "output">("input");
  const [portWidth, setPortWidth] = useState("1");
  const [portError, setPortError] = useState<string | null>(null);
  // 数值输入用本地文本状态：清空重输的中间态不能被 clamp 反弹回去。
  const [widthText, setWidthText] = useState(String(block.width));
  const [depthText, setDepthText] = useState(block.depth === undefined ? "16" : String(block.depth));

  useEffect(() => {
    setWidthText(String(block.width));
  }, [block.width]);

  useEffect(() => {
    if (block.depth !== undefined) {
      setDepthText(String(block.depth));
    }
  }, [block.depth]);
  const children = childrenOf(editor.doc, block.id);
  const depthKind = block.kind === "fifo" || block.kind === "memory";

  const commitName = (value: string): void => {
    editor.patchBlock(block.id, { name: value.slice(0, MAX_NAME_CHARS) }, "name");
  };
  const commitWidth = (value: string): void => {
    const parsed = Number.parseInt(value, 10);
    if (!Number.isFinite(parsed)) {
      return;
    }
    editor.patchBlock(block.id, { width: clampWidth(parsed) }, "width");
  };
  const commitDepth = (value: string): void => {
    if (block.kind !== "fifo" && block.kind !== "memory") {
      return;
    }
    const parsed = Number.parseInt(value, 10);
    if (!Number.isFinite(parsed)) {
      return;
    }
    const clamped = Math.min(MAX_DEPTH, Math.max(1, Math.trunc(parsed)));
    editor.patchBlock(block.id, { depth: clamped }, "depth");
  };
  const submitPort = (): void => {
    const name = portName.trim();
    const width = Number.parseInt(portWidth, 10);
    if (name === "") {
      setPortError("Port name is required.");
      return;
    }
    if (!Number.isFinite(width) || width < 1) {
      setPortError("Port width must be a positive integer.");
      return;
    }
    const error = editor.addPort(block.id, { name, direction: portDirection, width: clampWidth(width) });
    if (error !== null) {
      setPortError(error);
      return;
    }
    setPortError(null);
    setPortName("");
  };

  return (
    <div className="blocks-inspector">
      <div className="blocks-inspector-head">
        <p className="blocks-rail-title">Block</p>
        <span className="badge badge-info">{kindLabel(block.kind)}</span>
      </div>
      <label className="field">
        <span>Name</span>
        <input
          type="text"
          value={block.name}
          maxLength={MAX_NAME_CHARS}
          onChange={(event) => commitName(event.target.value)}
        />
      </label>
      <div className="blocks-field-row">
        <label className="field">
          <span>Width</span>
          <input
            type="text"
            inputMode="numeric"
            value={widthText}
            onChange={(event) => {
              setWidthText(event.target.value);
              commitWidth(event.target.value);
            }}
          />
        </label>
        {depthKind ? (
          <label className="field">
            <span>Depth</span>
            <input
              type="text"
              inputMode="numeric"
              value={depthText}
              onChange={(event) => {
                setDepthText(event.target.value);
                commitDepth(event.target.value);
              }}
            />
          </label>
        ) : null}
        {block.kind === "io" ? (
          <label className="field">
            <span>Top-level</span>
            <input type="text" readOnly value={block.io_direction ?? "input"} />
          </label>
        ) : null}
      </div>
      <label className="field">
        <span>Note</span>
        <textarea
          rows={2}
          value={block.note ?? ""}
          onChange={(event) => editor.patchBlock(block.id, { note: event.target.value }, "note")}
        />
      </label>
      {children.length === 0 ? null : (
        <div className="blocks-inspector-actions">
          <label className="blocks-check">
            <input
              type="checkbox"
              checked={block.collapsed}
              onChange={() => editor.toggleCollapsed(block.id)}
            />
            <span>Collapsed on canvas</span>
          </label>
          <button type="button" className="button small" onClick={() => editor.setScope(block.id)}>
            Enter subgraph ({children.length})
          </button>
        </div>
      )}

      <p className="blocks-subtitle">Ports ({block.ports.length})</p>
      <table className="table table-tight blocks-port-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Dir</th>
            <th>W</th>
            <th aria-label="actions" />
          </tr>
        </thead>
        <tbody>
          {block.ports.map((port) => (
            <tr key={port.id}>
              <td className="mono">{port.name}</td>
              <td>{port.direction === "input" ? "in" : "out"}</td>
              <td>{port.width}</td>
              <td>
                <button
                  type="button"
                  className="link-button"
                  title="Remove port and its nets"
                  onClick={() => editor.removePort(block.id, port.id)}
                >
                  ×
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="blocks-port-add">
        <input
          type="text"
          placeholder="port name"
          value={portName}
          maxLength={MAX_NAME_CHARS}
          onChange={(event) => setPortName(event.target.value)}
        />
        <select value={portDirection} onChange={(event) => setPortDirection(event.target.value === "output" ? "output" : "input")}>
          <option value="input">input</option>
          <option value="output">output</option>
        </select>
        <input
          type="text"
          inputMode="numeric"
          className="blocks-port-width"
          value={portWidth}
          onChange={(event) => setPortWidth(event.target.value)}
        />
        <button type="button" className="button small" onClick={submitPort}>
          Add
        </button>
      </div>
      {portError === null ? null : <p className="inline-error">{portError}</p>}

      <div className="blocks-inspector-actions">
        <button type="button" className="button small" onClick={() => editor.centerOnBlock(block.id)}>
          Center
        </button>
        <button type="button" className="button small" onClick={() => editor.duplicateSelection()}>
          Duplicate
        </button>
        <button type="button" className="button small" onClick={() => editor.deleteSelection()}>
          Delete
        </button>
      </div>
    </div>
  );
}

export function BlockInspector({ editor }: { editor: BlockEditor }): JSX.Element {
  if (editor.selectedNet !== null) {
    return <NetInspector net={editor.selectedNet} editor={editor} />;
  }
  const selected = editor.selectedBlocks;
  if (selected.length === 0) {
    return (
      <div className="blocks-inspector">
        <p className="blocks-rail-title">Inspector</p>
        <p className="muted blocks-rail-empty">
          Select a block to edit its name, width, depth and ports. Select a net to see its endpoints.
        </p>
      </div>
    );
  }
  if (selected.length > 1) {
    return (
      <div className="blocks-inspector">
        <p className="blocks-rail-title">Inspector</p>
        <p className="muted">{selected.length} blocks selected.</p>
        <ul className="plain-list blocks-selected-list">
          {selected.map((block) => (
            <li key={block.id} className="mono">{block.name}</li>
          ))}
        </ul>
        <div className="blocks-inspector-actions">
          <button type="button" className="button small" onClick={() => editor.duplicateSelection()}>
            Duplicate
          </button>
          <button type="button" className="button small" onClick={() => editor.deleteSelection()}>
            Delete
          </button>
        </div>
      </div>
    );
  }
  const block = selected[0];
  if (block === undefined) {
    return <div className="blocks-inspector" />;
  }
  return <BlockInspectorForm block={block} editor={editor} />;
}
