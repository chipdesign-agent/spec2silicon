/** 语义树：当前 scope 的块层级，点选/居中/进入子图；只读视图，编辑走检查器。 */
import { useState } from "react";

import { childrenOf } from "../../lib/blockdiagram/doc";
import type { CanvasBlock } from "../../lib/blockdiagram/types";
import type { ModuleKind } from "../../lib/rtlDesign";
import type { BlockEditor } from "./useBlockEditor";

const KIND_LABEL: Record<ModuleKind, string> = {
  io: "IO",
  register: "Reg",
  mux: "Mux",
  fifo: "FIFO",
  alu: "ALU",
  logic: "Logic",
  counter: "Counter",
  memory: "Mem",
};

export function kindLabel(kind: ModuleKind): string {
  return KIND_LABEL[kind];
}

interface TreeItemProps {
  block: CanvasBlock;
  depth: number;
  editor: BlockEditor;
  issueCount: (blockId: string) => number;
}

function TreeItem({ block, depth, editor, issueCount }: TreeItemProps): JSX.Element {
  const [expanded, setExpanded] = useState(false);
  const children = childrenOf(editor.doc, block.id);
  const selected = editor.selection.blocks.includes(block.id);
  const problems = issueCount(block.id);
  const pad = 8 + depth * 14;
  return (
    <li>
      <div className={`blocks-tree-row${selected ? " blocks-tree-row-active" : ""}`} style={{ paddingLeft: `${pad}px` }}>
        {children.length === 0 ? (
          <span className="blocks-tree-twist" aria-hidden="true" />
        ) : (
          <button
            type="button"
            className="blocks-tree-twist"
            aria-label={expanded ? `Collapse ${block.name}` : `Expand ${block.name}`}
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? "▾" : "▸"}
          </button>
        )}
        <button
          type="button"
          className="blocks-tree-label"
          title={`${block.name} · ${kindLabel(block.kind)}${problems > 0 ? ` · ${problems} issue(s)` : ""}`}
          onClick={() => editor.setSelection({ blocks: [block.id], net: null })}
          onDoubleClick={() => editor.centerOnBlock(block.id)}
        >
          <span className={`blocks-tree-kind blocks-kind-${block.kind}`}>{kindLabel(block.kind)}</span>
          <span className="blocks-tree-name mono">{block.name}</span>
          {block.collapsed && children.length > 0 ? <span className="badge badge-muted">collapsed</span> : null}
          {problems > 0 ? <span className="badge badge-warn">{problems}</span> : null}
        </button>
        {children.length === 0 ? null : (
          <button
            type="button"
            className="blocks-tree-enter"
            title="Enter subgraph"
            onClick={() => editor.setScope(block.id)}
          >
            ↳
          </button>
        )}
      </div>
      {expanded && children.length > 0 ? (
        <ul className="blocks-tree-children">
          {children.map((child) => (
            <TreeItem key={child.id} block={child} depth={depth + 1} editor={editor} issueCount={issueCount} />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

interface SemanticTreeProps {
  editor: BlockEditor;
  /** 折叠为图标栏：每块只留一个 kind 角标，宽屏紧张时腾出画布。 */
  collapsed?: boolean;
  onToggleCollapse?: () => void;
}

export function SemanticTree({ editor, collapsed = false, onToggleCollapse }: SemanticTreeProps): JSX.Element {
  const roots = editor.blocks;
  const counts = new Map<string, number>();
  for (const issue of editor.issues) {
    if (issue.block_id !== null) {
      counts.set(issue.block_id, (counts.get(issue.block_id) ?? 0) + 1);
    }
  }
  const issueCount = (blockId: string): number => counts.get(blockId) ?? 0;

  if (collapsed) {
    return (
      <div className="blocks-tree blocks-tree-collapsed">
        <button
          type="button"
          className="blocks-tree-toggle"
          aria-label="Expand semantic tree"
          title="Expand the semantic tree"
          onClick={() => onToggleCollapse?.()}
        >
          ▸
        </button>
        <ul className="blocks-icon-rail" aria-label="Blocks in scope">
          {roots.map((block) => {
            const selected = editor.selection.blocks.includes(block.id);
            return (
              <li key={block.id}>
                <button
                  type="button"
                  className={`blocks-icon-btn${selected ? " blocks-icon-btn-active" : ""}`}
                  title={`${block.name} · ${kindLabel(block.kind)}`}
                  aria-label={block.name}
                  onClick={() => editor.setSelection({ blocks: [block.id], net: null })}
                  onDoubleClick={() => editor.centerOnBlock(block.id)}
                >
                  {kindLabel(block.kind)}
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    );
  }

  return (
    <div className="blocks-tree">
      <div className="blocks-rail-title-row">
        <p className="blocks-rail-title">Semantic tree</p>
        {onToggleCollapse === undefined ? null : (
          <button
            type="button"
            className="blocks-tree-toggle"
            aria-label="Collapse semantic tree"
            title="Collapse to an icon rail"
            onClick={onToggleCollapse}
          >
            ◂
          </button>
        )}
      </div>
      {roots.length === 0 ? (
        <p className="muted blocks-rail-empty">This scope has no blocks yet.</p>
      ) : (
        <ul className="blocks-tree-root">
          {roots.map((block) => (
            <TreeItem key={block.id} block={block} depth={0} editor={editor} issueCount={issueCount} />
          ))}
        </ul>
      )}
      <p className="muted blocks-rail-note">
        {roots.length} block(s) in scope
        {editor.scopePath.length === 0 ? " · root diagram" : ` · inside ${editor.scopePath[editor.scopePath.length - 1]?.name ?? "?"}`}
      </p>
    </div>
  );
}
