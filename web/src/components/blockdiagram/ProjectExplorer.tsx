/**
 * Project Explorer：当前 scope 的对象导航（不是内部数据结构 dump）。
 *
 * - 按 Inputs / Outputs / Registers / Counters / Memory / Logic 分组，组可折叠；
 * - 有子图的块可以展开/进入子图，双击与右键菜单都能定位；
 * - 搜索同时覆盖块名、端口名与连线网名；
 * - 选中行与画布选择同源：改一边另一边跟着亮。
 */
import { useMemo, useState } from "react";

import { childrenOf, listNets } from "../../lib/blockdiagram/doc";
import {
  compactKindLabel,
  EXPLORER_GROUPS,
  explorerGroup,
  kindLabel,
  type ExplorerGroupId,
} from "../../lib/blockdiagram/kinds";
import type { CanvasBlock, CanvasNet } from "../../lib/blockdiagram/types";
import type { BlockEditor } from "./useBlockEditor";
import { CloseIcon, KindIcon, PanelLeftIcon, SearchIcon } from "./icons";

interface ProjectExplorerProps {
  editor: BlockEditor;
  collapsed: boolean;
  onToggleCollapse: () => void;
  /** 右键 “Edit” 要切到 Inspector Tab 并选中对象。 */
  onInspect: () => void;
}

interface MenuState {
  x: number;
  y: number;
  blockId: string;
}

function portCount(block: CanvasBlock): string {
  return `${block.ports.length}p · w${block.width}`;
}

export function ProjectExplorer({ editor, collapsed, onToggleCollapse, onInspect }: ProjectExplorerProps): JSX.Element {
  const [query, setQuery] = useState("");
  const [closedGroups, setClosedGroups] = useState<ReadonlySet<ExplorerGroupId>>(() => new Set());
  const [collapsedBlocks, setCollapsedBlocks] = useState<ReadonlySet<string>>(() => new Set());
  const [menu, setMenu] = useState<MenuState | null>(null);

  const issueCounts = useMemo(() => {
    const map = new Map<string, number>();
    for (const issue of editor.issues) {
      if (issue.block_id !== null) {
        map.set(issue.block_id, (map.get(issue.block_id) ?? 0) + 1);
      }
    }
    return map;
  }, [editor.issues]);

  const nets = useMemo(() => listNets(editor.doc, editor.scopeId), [editor.doc, editor.scopeId]);
  const selected = useMemo(() => new Set(editor.selection.blocks), [editor.selection.blocks]);
  const needle = query.trim().toLowerCase();

  // 搜索命中的块：块名、类型标签、端口名任一命中；子图块保留祖先路径。
  const hits = useMemo(() => {
    if (needle === "") {
      return [];
    }
    const rows: { block: CanvasBlock; depth: number }[] = [];
    const walk = (blocks: readonly CanvasBlock[], depth: number): void => {
      for (const block of blocks) {
        rows.push({ block, depth });
        if (!collapsedBlocks.has(block.id)) {
          walk(childrenOf(editor.doc, block.id), depth + 1);
        }
      }
    };
    walk(editor.blocks, 0);
    return rows.filter(({ block }) => {
      if (block.name.toLowerCase().includes(needle) || kindLabel(block.kind).toLowerCase().includes(needle)) {
        return true;
      }
      return block.ports.some((port) => port.name.toLowerCase().includes(needle));
    });
  }, [collapsedBlocks, editor.blocks, editor.doc, needle]);

  const netHits = useMemo(() => {
    if (needle === "") {
      return [];
    }
    return nets.filter((net) => {
      const from = editor.doc.blocks[net.from.block];
      const to = editor.doc.blocks[net.to.block];
      const label = `${from?.name ?? ""}.${from?.ports.find((port) => port.id === net.from.port)?.name ?? ""}`;
      const target = `${to?.name ?? ""}.${to?.ports.find((port) => port.id === net.to.port)?.name ?? ""}`;
      return label.toLowerCase().includes(needle) || target.toLowerCase().includes(needle);
    });
  }, [editor.doc.blocks, needle, nets]);

  const grouped = useMemo(() => {
    const buckets = new Map<ExplorerGroupId, CanvasBlock[]>();
    for (const block of editor.blocks) {
      const group = explorerGroup(block);
      const list = buckets.get(group) ?? [];
      list.push(block);
      buckets.set(group, list);
    }
    for (const list of buckets.values()) {
      list.sort((left, right) => left.name.localeCompare(right.name));
    }
    return buckets;
  }, [editor.blocks]);

  const select = (blockId: string): void => {
    editor.setSelection({ blocks: [blockId], net: null });
  };

  const locate = (blockId: string): void => {
    editor.setSelection({ blocks: [blockId], net: null });
    editor.centerOnBlock(blockId);
  };

  const selectNet = (net: CanvasNet): void => {
    editor.setSelection({ blocks: [], net: net.id });
    editor.centerOnNet(net.id);
  };

  const netLabel = (net: CanvasNet): string => {
    const fromBlock = editor.doc.blocks[net.from.block];
    const toBlock = editor.doc.blocks[net.to.block];
    const from = fromBlock?.ports.find((port) => port.id === net.from.port)?.name ?? "?";
    const to = toBlock?.ports.find((port) => port.id === net.to.port)?.name ?? "?";
    return `${fromBlock?.name ?? "?"}.${from} → ${toBlock?.name ?? "?"}.${to}`;
  };

  const menuBlock = menu === null ? null : editor.doc.blocks[menu.blockId] ?? null;

  if (collapsed) {
    return (
      <aside className="ws-side-panel ws-explorer is-collapsed" aria-label="Project explorer">
        <button
          type="button"
          className="ws-panel-toggle"
          aria-label="Expand project explorer"
          title="Expand the project explorer"
          onClick={onToggleCollapse}
        >
          <PanelLeftIcon size={14} />
        </button>
        <ul className="ws-explorer-rail" aria-label="Blocks in scope">
          {editor.blocks.map((block) => (
            <li key={block.id}>
              <button
                type="button"
                className={`ws-tool${selected.has(block.id) ? " is-active" : ""}`}
                title={`${block.name} · ${kindLabel(block.kind)}`}
                aria-label={block.name}
                onClick={() => locate(block.id)}
              >
                <KindIcon kind={block.kind} io={block.io_direction} />
              </button>
            </li>
          ))}
        </ul>
      </aside>
    );
  }

  return (
    <aside className="ws-side-panel ws-explorer" aria-label="Project explorer">
      <div className="ws-panel-head">
        <span className="ws-panel-title">Explorer</span>
        <button
          type="button"
          className="ws-panel-toggle"
          aria-label="Collapse project explorer"
          title="Collapse the project explorer"
          onClick={onToggleCollapse}
        >
          <PanelLeftIcon size={14} />
        </button>
      </div>

      <div className="ws-explorer-project">
        <span className="ws-explorer-project-name mono">{editor.design}</span>
        <span className="ws-explorer-project-scope muted">
          {editor.scopePath.length === 0
            ? "root diagram"
            : editor.scopePath.map((block) => block.name).join(" / ")}
        </span>
      </div>

      <label className="ws-search">
        <SearchIcon size={13} />
        <input
          type="search"
          aria-label="Search blocks, ports and nets"
          placeholder="Search blocks, ports, nets"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        {query === "" ? null : (
          <button type="button" className="ws-search-clear" aria-label="Clear search" onClick={() => setQuery("")}>
            <CloseIcon size={12} />
          </button>
        )}
      </label>

      <div className="ws-explorer-body">
        {needle !== "" ? (
          <div className="ws-tree" role="tree" aria-label="Search results">
            <p className="ws-tree-caption muted">
              {hits.length} block(s) · {netHits.length} net(s)
            </p>
            {hits.map(({ block, depth }) => (
              <button
                key={block.id}
                type="button"
                role="treeitem"
                aria-selected={selected.has(block.id)}
                className={`ws-tree-row${selected.has(block.id) ? " is-selected" : ""}`}
                style={{ paddingLeft: `${6 + Math.min(depth, 4) * 12}px` }}
                onClick={() => locate(block.id)}
                onDoubleClick={() => (childrenOf(editor.doc, block.id).length > 0 ? editor.setScope(block.id) : locate(block.id))}
              >
                <span className={`ws-kind-icon ws-k-${block.kind}`}>
                  <KindIcon kind={block.kind} io={block.io_direction} />
                </span>
                <span className="ws-tree-name mono">{block.name}</span>
                <span className="ws-tree-meta muted">{compactKindLabel(block)}</span>
              </button>
            ))}
            {netHits.map((net) => (
              <button
                key={net.id}
                type="button"
                className={`ws-tree-row${editor.selection.net === net.id ? " is-selected" : ""}`}
                onClick={() => selectNet(net)}
              >
                <span className="ws-kind-icon ws-k-net" aria-hidden="true">
                  ≡
                </span>
                <span className="ws-tree-name mono">{netLabel(net)}</span>
                <span className="ws-tree-meta muted">net</span>
              </button>
            ))}
            {hits.length === 0 && netHits.length === 0 ? (
              <p className="ws-tree-empty muted">Nothing matches “{query.trim()}”.</p>
            ) : null}
          </div>
        ) : (
          <div className="ws-tree" role="tree" aria-label="Project objects">
            {editor.blocks.length === 0 ? (
              <p className="ws-tree-empty muted">This scope is empty. Use Add in the toolbar to place a block.</p>
            ) : null}
            {EXPLORER_GROUPS.map((group) => {
              const blocks = grouped.get(group.id) ?? [];
              if (blocks.length === 0) {
                return null;
              }
              const open = !closedGroups.has(group.id);
              return (
                <section key={group.id} className="ws-tree-group">
                  <button
                    type="button"
                    className="ws-tree-group-head"
                    aria-expanded={open}
                    onClick={() =>
                      setClosedGroups((prev) => {
                        const next = new Set(prev);
                        if (next.has(group.id)) {
                          next.delete(group.id);
                        } else {
                          next.add(group.id);
                        }
                        return next;
                      })
                    }
                  >
                    <span className={`ws-tree-caret${open ? " is-open" : ""}`} aria-hidden="true">
                      ▸
                    </span>
                    <span>{group.title}</span>
                    <span className="ws-tree-count muted">{blocks.length}</span>
                  </button>
                  {open ? (
                    <ul className="ws-tree-list">
                      {blocks.map((block) => (
                        <ExplorerItem
                          key={`${group.id}-${block.id}`}
                          block={block}
                          depth={0}
                          editor={editor}
                          selected={selected}
                          issueCounts={issueCounts}
                          collapsedBlocks={collapsedBlocks}
                          onCollapseToggle={(id) =>
                            setCollapsedBlocks((prev) => {
                              const next = new Set(prev);
                              if (next.has(id)) {
                                next.delete(id);
                              } else {
                                next.add(id);
                              }
                              return next;
                            })
                          }
                          onSelect={select}
                          onLocate={locate}
                          onMenu={(x, y) => setMenu({ x, y, blockId: block.id })}
                        />
                      ))}
                    </ul>
                  ) : null}
                </section>
              );
            })}

            {nets.length > 0 ? (
              <section className="ws-tree-group">
                <div className="ws-tree-group-head is-static">
                  <span className="ws-tree-caret is-open" aria-hidden="true">
                    ▸
                  </span>
                  <span>Nets</span>
                  <span className="ws-tree-count muted">{nets.length}</span>
                </div>
                <ul className="ws-tree-list">
                  {nets.map((net) => (
                    <li key={net.id}>
                      <button
                        type="button"
                        className={`ws-tree-row${editor.selection.net === net.id ? " is-selected" : ""}`}
                        onClick={() => selectNet(net)}
                        onDoubleClick={() => selectNet(net)}
                      >
                        <span className="ws-kind-icon ws-k-net" aria-hidden="true">
                          ≡
                        </span>
                        <span className="ws-tree-name mono">{netLabel(net)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
          </div>
        )}
      </div>

      {menuBlock === null ? null : (
        <>
          <button type="button" className="ws-menu-backdrop" aria-label="Close menu" tabIndex={-1} onClick={() => setMenu(null)} />
          <div className="ws-menu ws-explorer-menu" role="menu" style={{ left: `${menu?.x ?? 0}px`, top: `${menu?.y ?? 0}px` }}>
            <button
              type="button"
              role="menuitem"
              className="ws-menu-item"
              onClick={() => {
                locate(menuBlock.id);
                setMenu(null);
              }}
            >
              <span>Locate on canvas</span>
            </button>
            <button
              type="button"
              role="menuitem"
              className="ws-menu-item"
              onClick={() => {
                select(menuBlock.id);
                onInspect();
                setMenu(null);
              }}
            >
              <span>Edit in Inspector</span>
            </button>
            {childrenOf(editor.doc, menuBlock.id).length > 0 ? (
              <button
                type="button"
                role="menuitem"
                className="ws-menu-item"
                onClick={() => {
                  editor.setScope(menuBlock.id);
                  setMenu(null);
                }}
              >
                <span>Enter subgraph</span>
              </button>
            ) : null}
            <div className="ws-menu-sep" role="separator" />
            <button
              type="button"
              role="menuitem"
              className="ws-menu-item is-danger"
              onClick={() => {
                editor.setSelection({ blocks: [menuBlock.id], net: null });
                editor.deleteSelection();
                setMenu(null);
              }}
            >
              <span>Delete block</span>
            </button>
          </div>
        </>
      )}
    </aside>
  );
}

interface ExplorerItemProps {
  block: CanvasBlock;
  depth: number;
  editor: BlockEditor;
  selected: ReadonlySet<string>;
  issueCounts: ReadonlyMap<string, number>;
  collapsedBlocks: ReadonlySet<string>;
  onCollapseToggle: (id: string) => void;
  onSelect: (id: string) => void;
  onLocate: (id: string) => void;
  onMenu: (x: number, y: number) => void;
}

/** 单行：可展开的块在同一 scope 下继续展开它的子图成员。 */
function ExplorerItem(props: ExplorerItemProps): JSX.Element {
  const { block, depth, editor, selected, issueCounts, collapsedBlocks } = props;
  const children = childrenOf(editor.doc, block.id);
  const open = !collapsedBlocks.has(block.id);
  const isSelected = selected.has(block.id);
  const issues = issueCounts.get(block.id) ?? 0;

  return (
    <li role="treeitem" aria-selected={isSelected} aria-expanded={children.length === 0 ? undefined : open}>
      <div
        className={`ws-tree-row${isSelected ? " is-selected" : ""}`}
        style={{ paddingLeft: `${6 + Math.min(depth, 5) * 12}px` }}
        onContextMenu={(event) => {
          event.preventDefault();
          props.onMenu(event.clientX, event.clientY);
        }}
      >
        {children.length === 0 ? (
          <span className="ws-tree-caret is-empty" aria-hidden="true" />
        ) : (
          <button
            type="button"
            className={`ws-tree-caret${open ? " is-open" : ""}`}
            aria-label={open ? `Collapse ${block.name}` : `Expand ${block.name}`}
            onClick={(event) => {
              event.stopPropagation();
              props.onCollapseToggle(block.id);
            }}
          >
            ▸
          </button>
        )}
        <button
          type="button"
          className="ws-tree-main"
          title={`${block.name} · ${kindLabel(block.kind)} · ${portCount(block)}`}
          onClick={() => props.onSelect(block.id)}
          onDoubleClick={() => (children.length > 0 ? editor.setScope(block.id) : props.onLocate(block.id))}
        >
          <span className={`ws-kind-icon ws-k-${block.kind}`}>
            <KindIcon kind={block.kind} io={block.io_direction} />
          </span>
          <span className="ws-tree-name mono">{block.name}</span>
          <span className="ws-tree-meta muted">{portCount(block)}</span>
          {issues > 0 ? <span className="ws-tree-count is-warn">{issues}</span> : null}
        </button>
        {children.length === 0 ? null : (
          <button
            type="button"
            className="ws-tree-enter"
            title="Enter subgraph"
            aria-label={`Enter ${block.name}`}
            onClick={() => editor.setScope(block.id)}
          >
            ↳
          </button>
        )}
      </div>
      {children.length > 0 && open ? (
        <ul className="ws-tree-list">
          {children.map((child) => (
            <ExplorerItem
              key={child.id}
              block={child}
              depth={depth + 1}
              editor={editor}
              selected={selected}
              issueCounts={issueCounts}
              collapsedBlocks={collapsedBlocks}
              onCollapseToggle={props.onCollapseToggle}
              onSelect={props.onSelect}
              onLocate={props.onLocate}
              onMenu={props.onMenu}
            />
          ))}
        </ul>
      ) : null}
    </li>
  );
}
