/** 工具条：设计切换、加块、布局、撤销、缩放、导入导出与子图面包屑。 */
import { useState } from "react";
import { Link } from "react-router-dom";

import { MODULE_LIBRARY, type ModuleKind } from "../../lib/rtlDesign";
import { triggerDownload } from "../../lib/download";
import { DESIGN_IDS, type BlockEditor, type DesignId } from "./useBlockEditor";

function isDesignId(value: string): value is DesignId {
  return (DESIGN_IDS as readonly string[]).includes(value);
}

export function CanvasToolbar({ editor, onAskAi }: { editor: BlockEditor; onAskAi?: () => void }): JSX.Element {
  const [addKind, setAddKind] = useState<Exclude<ModuleKind, "io">>("register");
  const [armed, setArmed] = useState<"template" | "clear" | null>(null);

  const exportJson = (): void => {
    triggerDownload(new Blob([editor.exportJson()], { type: "application/json" }), `rtl-canvas-${editor.design}.json`);
  };

  return (
    <header className="blocks-toolbar">
      <div className="blocks-toolbar-row">
        <div className="blocks-toolbar-group">
          <Link
            className="button small blocks-back-link"
            to="/"
            aria-label="Back to console"
            title="Leave the immersive canvas (Esc) and return to the console"
          >
            ← Console
          </Link>
          <label className="field blocks-inline-field">
            <span>Design</span>
            <select
              value={editor.design}
              onChange={(event) => {
                if (isDesignId(event.target.value)) {
                  editor.setDesign(event.target.value);
                }
              }}
            >
              {DESIGN_IDS.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
          </label>
          <label className="field blocks-inline-field">
            <span>Add</span>
            <select
              value={addKind}
              onChange={(event) => {
                const next = MODULE_LIBRARY.find((entry) => entry.kind === event.target.value);
                if (next !== undefined) {
                  setAddKind(next.kind);
                }
              }}
            >
              {MODULE_LIBRARY.map((entry) => (
                <option key={entry.kind} value={entry.kind}>
                  {entry.label}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="button small" onClick={() => editor.addBlock(addKind)}>
            Add block
          </button>
          <button type="button" className="button small" onClick={() => editor.addBlock("io", "input")}>
            In pin
          </button>
          <button type="button" className="button small" onClick={() => editor.addBlock("io", "output")}>
            Out pin
          </button>
        </div>

        <div className="blocks-toolbar-group">
          <button
            type="button"
            className="button small"
            disabled={!editor.canUndo}
            title={editor.undoLabel ?? "Nothing to undo"}
            onClick={() => editor.undo()}
          >
            Undo
          </button>
          <button
            type="button"
            className="button small"
            disabled={!editor.canRedo}
            title={editor.redoLabel ?? "Nothing to redo"}
            onClick={() => editor.redo()}
          >
            Redo
          </button>
          <button
            type="button"
            className="button small"
            disabled={editor.layoutRunning}
            onClick={() => void editor.runLayout()}
          >
            {editor.layoutRunning ? "Laying out…" : "Auto layout"}
          </button>
          <button
            type="button"
            className="button small"
            onClick={() => {
              if (armed === "template") {
                editor.loadTemplate();
                setArmed(null);
                return;
              }
              setArmed("template");
            }}
          >
            {armed === "template" ? "Confirm template" : "Template"}
          </button>
          <button
            type="button"
            className="button small"
            onClick={() => {
              if (armed === "clear") {
                editor.clearDiagram();
                setArmed(null);
                return;
              }
              setArmed("clear");
            }}
          >
            {armed === "clear" ? "Confirm clear" : "Clear"}
          </button>
          <button type="button" className="button small" onClick={exportJson}>
            Export JSON
          </button>
          <button
            type="button"
            className="button small"
            aria-label="Ask AI about the selected block"
            title="Ask the AI about the selected block (focuses the prompt)"
            onClick={() => onAskAi?.()}
            disabled={onAskAi === undefined}
          >
            Ask AI
          </button>
        </div>

        <div className="blocks-toolbar-group">
          <select
            aria-label="Symbol style"
            value={editor.style}
            onChange={(event) => editor.setStyle(event.target.value === "card" ? "card" : "schematic")}
          >
            <option value="schematic">schematic</option>
            <option value="card">card</option>
          </select>
          <label className="blocks-check">
            <input type="checkbox" checked={editor.showGrid} onChange={(event) => editor.setShowGrid(event.target.checked)} />
            <span>Grid</span>
          </label>
          <label className="blocks-check" title="Show net names on long single-bit wires (net labels appear when zoomed in)">
            <input
              type="checkbox"
              checked={editor.showNetNames}
              onChange={(event) => editor.setShowNetNames(event.target.checked)}
            />
            <span>Net names</span>
          </label>
          <button type="button" className="button small" onClick={() => editor.zoomBy(1 / 1.2)} title="Zoom out">
            −
          </button>
          <span className="mono blocks-zoom">{editor.zoomPercent}%</span>
          <button type="button" className="button small" onClick={() => editor.zoomBy(1.2)} title="Zoom in">
            +
          </button>
          <button type="button" className="button small" onClick={() => editor.fitToContent()} title="Fit (F)">
            Fit
          </button>
        </div>
      </div>

      <nav className="blocks-breadcrumb" aria-label="Scope">
        <button type="button" className={`link-button${editor.scopeId === null ? " blocks-scope-current" : ""}`} onClick={() => editor.setScope(null)}>
          Root
        </button>
        {editor.scopePath.map((block) => (
          <span key={block.id} className="blocks-breadcrumb-item">
            <span className="muted">/</span>
            <button
              type="button"
              className={`link-button${editor.scopeId === block.id ? " blocks-scope-current" : ""}`}
              onClick={() => editor.setScope(block.id)}
            >
              {block.name}
            </button>
          </span>
        ))}
        <span className="muted blocks-breadcrumb-hint">
          Double-click a block with children, or use ↳ in the tree, to edit its subgraph.
        </span>
      </nav>
    </header>
  );
}
