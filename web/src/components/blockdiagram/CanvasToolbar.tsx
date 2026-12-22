/**
 * Design 工作区工具条（第二层）：编辑工具 / 画布操作 / More 菜单三组。
 *
 * 约定：
 * - 图标按钮统一 26px、带 Tooltip 与 aria 名称，激活工具有明确的 is-active 态；
 * - “添加块”是放置工具：选中后点击画布落块，位置吸附网格并进撤销栈；
 * - 破坏性操作（清空画布）在菜单内二次确认，不弹原生对话框；
 * - Ask AI 不混在编辑按钮里：由右侧 AI 面板承接，这里的入口只是切换面板。
 */
import { useEffect, useRef, useState } from "react";

import type { CanvasTool } from "../../lib/blockdiagram/tools";
import { placeTool, toolMatches } from "../../lib/blockdiagram/tools";
import { triggerDownload } from "../../lib/download";
import { MODULE_LIBRARY } from "../../lib/rtlDesign";
import type { BlockEditor } from "./useBlockEditor";
import {
  AddIcon,
  ChevronIcon,
  ExportIcon,
  FitIcon,
  GridIcon,
  KindIcon,
  LabelIcon,
  LayoutIcon,
  MoreIcon,
  RedoIcon,
  SelectIcon,
  SparkleIcon,
  TemplateIcon,
  TrashIcon,
  UndoIcon,
  ZoomInIcon,
  ZoomOutIcon,
} from "./icons";

interface ToolButtonProps {
  label: string;
  title?: string;
  active?: boolean;
  pressed?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: JSX.Element;
}

function ToolButton({ label, title, active = false, pressed, disabled, onClick, children }: ToolButtonProps): JSX.Element {
  return (
    <button
      type="button"
      className={`ws-tool${active ? " is-active" : ""}`}
      aria-label={label}
      aria-pressed={pressed ?? (active ? true : undefined)}
      title={title ?? label}
      disabled={disabled}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

interface CanvasToolbarProps {
  editor: BlockEditor;
  tool: CanvasTool;
  onToolChange: (tool: CanvasTool) => void;
  onAskAi?: () => void;
  onAskChanges?: () => void;
  onSelectArea?: () => void;
  onOpenSelection?: () => void;
  onCommandPalette: () => void;
  onImport?: () => void;
  onExport?: () => void;
  onClear?: () => void;
  readOnly?: boolean;
  aiLabel?: string;
}

export function CanvasToolbar({ editor, tool, onToolChange, onAskAi, onAskChanges, onSelectArea, onOpenSelection,
  onCommandPalette, onImport, onExport, onClear, readOnly = false, aiLabel = "Ask AI" }: CanvasToolbarProps): JSX.Element {
  const [menu, setMenu] = useState<"add" | "more" | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const barRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (menu === null) {
      setConfirmClear(false);
      return;
    }
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key === "Escape") {
        setMenu(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [menu]);

  const exportJson = (): void => {
    setMenu(null);
    if (onExport) { onExport(); return; }
    triggerDownload(
      new Blob([editor.exportJson()], { type: "application/json" }),
      `rtl-canvas-${editor.design}.json`,
    );
  };

  return (
    <div className="ws-toolbar" role="toolbar" aria-label="Design tools" ref={barRef}>
      <div className="ws-toolgroup" role="group" aria-label="Editing">
        <ToolButton
          label="Select tool"
          title="Select and move blocks (Esc returns to select)"
          active={tool.mode === "select"}
          onClick={() => onToolChange({ mode: "select" })}
        >
          <SelectIcon />
        </ToolButton>
        {onSelectArea ? <ToolButton label="Select area" pressed={tool.mode === "region"} active={tool.mode === "region"} onClick={onSelectArea}>
          <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75">
            <rect x="4" y="4" width="16" height="16" rx="2" strokeDasharray="3 2" />
          </svg>
        </ToolButton> : null}
        {onOpenSelection ? <ToolButton label="Selection Copilot" onClick={onOpenSelection}><SparkleIcon /></ToolButton> : null}

        <div className="ws-menu-wrap">
          <button
            type="button"
            className={`ws-tool ws-tool-with-label${tool.mode === "place" && tool.kind !== "io" ? " is-active" : ""}`}
            aria-label="Add block"
            disabled={readOnly}
            aria-haspopup="menu"
            aria-expanded={menu === "add"}
            title="Add a block: pick a type, then click the canvas"
            onClick={() => setMenu(menu === "add" ? null : "add")}
          >
            <AddIcon />
            <span>Add</span>
            <ChevronIcon size={11} open={menu === "add"} />
          </button>
          {menu === "add" ? (
            <div className="ws-menu" role="menu" aria-label="Block types">
              {MODULE_LIBRARY.map((entry) => (
                <button
                  key={entry.kind}
                  type="button"
                  role="menuitem"
                  className={`ws-menu-item${toolMatches(tool, entry.kind) ? " is-active" : ""}`}
                  onClick={() => {
                    onToolChange(placeTool(entry.kind));
                    setMenu(null);
                  }}
                >
                  <KindIcon kind={entry.kind} />
                  <span>Add {entry.label.toLowerCase()}</span>
                </button>
              ))}
              <div className="ws-menu-sep" role="separator" />
              <button
                type="button"
                role="menuitem"
                className={`ws-menu-item${toolMatches(tool, "io", "input") ? " is-active" : ""}`}
                onClick={() => {
                  onToolChange(placeTool("io", "input"));
                  setMenu(null);
                }}
              >
                <KindIcon kind="io" io="input" />
                <span>Add input pin</span>
              </button>
              <button
                type="button"
                role="menuitem"
                className={`ws-menu-item${toolMatches(tool, "io", "output") ? " is-active" : ""}`}
                onClick={() => {
                  onToolChange(placeTool("io", "output"));
                  setMenu(null);
                }}
              >
                <KindIcon kind="io" io="output" />
                <span>Add output pin</span>
              </button>
            </div>
          ) : null}
        </div>

        <ToolButton
          label="Add input pin"
          disabled={readOnly}
          title="Place an input pin on the canvas"
          active={toolMatches(tool, "io", "input")}
          onClick={() => onToolChange(placeTool("io", "input"))}
        >
          <KindIcon kind="io" io="input" />
        </ToolButton>
        <ToolButton
          label="Add output pin"
          disabled={readOnly}
          title="Place an output pin on the canvas"
          active={toolMatches(tool, "io", "output")}
          onClick={() => onToolChange(placeTool("io", "output"))}
        >
          <KindIcon kind="io" io="output" />
        </ToolButton>
      </div>

      <span className="ws-toolbar-sep" aria-hidden="true" />

      <div className="ws-toolgroup" role="group" aria-label="Canvas">
        <ToolButton
          label="Auto layout"
          title={editor.layoutRunning ? "Laying out…" : "Auto layout and fit the diagram"}
          disabled={readOnly || editor.layoutRunning}
          onClick={() => void editor.runLayout()}
        >
          <LayoutIcon />
        </ToolButton>
        <ToolButton label="Zoom out" onClick={() => editor.zoomBy(1 / 1.2)}>
          <ZoomOutIcon />
        </ToolButton>
        <span className="ws-zoom mono" aria-label="Zoom level">
          {editor.zoomPercent}%
        </span>
        <ToolButton label="Zoom in" onClick={() => editor.zoomBy(1.2)}>
          <ZoomInIcon />
        </ToolButton>
        <ToolButton label="Fit to screen" title="Fit the whole diagram (F)" onClick={() => editor.fitToContent()}>
          <FitIcon />
        </ToolButton>
        <ToolButton
          label="Undo"
          title={editor.undoLabel === null ? "Nothing to undo" : `Undo ${editor.undoLabel}`}
          disabled={readOnly || !editor.canUndo}
          onClick={() => editor.undo()}
        >
          <UndoIcon />
        </ToolButton>
        <ToolButton
          label="Redo"
          title={editor.redoLabel === null ? "Nothing to redo" : `Redo ${editor.redoLabel}`}
          disabled={readOnly || !editor.canRedo}
          onClick={() => editor.redo()}
        >
          <RedoIcon />
        </ToolButton>
        <ToolButton
          label="Toggle grid"
          title={editor.showGrid ? "Hide grid" : "Show grid"}
          pressed={editor.showGrid}
          onClick={() => editor.setShowGrid(!editor.showGrid)}
        >
          <GridIcon />
        </ToolButton>
        <ToolButton
          label="Toggle net names"
          title={editor.showNetNames ? "Hide net names" : "Show net names"}
          pressed={editor.showNetNames}
          onClick={() => editor.setShowNetNames(!editor.showNetNames)}
        >
          <LabelIcon />
        </ToolButton>
      </div>

      <span className="ws-toolbar-sep" aria-hidden="true" />

      <div className="ws-toolgroup" role="group" aria-label="More">
        {onAskAi ? <ToolButton label={aiLabel} title="Ask the AI about the current selection" onClick={onAskAi}>
          <SparkleIcon />
        </ToolButton> : null}
        {onAskChanges ? <ToolButton label="Ask for changes" disabled={readOnly} onClick={onAskChanges}>
          <SparkleIcon />
        </ToolButton> : null}
        <div className="ws-menu-wrap">
          <button
            type="button"
            className={`ws-tool${menu === "more" ? " is-active" : ""}`}
            aria-label="More actions"
            aria-haspopup="menu"
            aria-expanded={menu === "more"}
            title="Template, export, symbol style"
            onClick={() => setMenu(menu === "more" ? null : "more")}
          >
            <MoreIcon />
          </button>
          {menu === "more" ? (
            <div className="ws-menu ws-menu-end" role="menu" aria-label="More actions">
              {!onClear ? <button
                type="button"
                role="menuitem"
                className="ws-menu-item"
                onClick={() => {
                  editor.loadTemplate();
                  setMenu(null);
                }}
              >
                <TemplateIcon />
                <span>Reset to template</span>
              </button> : null}
              {onImport ? <button type="button" role="menuitem" className="ws-menu-item" disabled={readOnly}
                onClick={() => { setMenu(null); onImport(); }}><AddIcon /><span>Import diagram JSON</span></button> : null}
              <button
                type="button"
                role="menuitem"
                className="ws-menu-item"
                onClick={() => {
                  onCommandPalette();
                  setMenu(null);
                }}
              >
                <MoreIcon />
                <span>Command palette</span>
                <span className="ws-menu-hint">Ctrl K</span>
              </button>
              <button type="button" role="menuitem" className="ws-menu-item" onClick={exportJson}>
                <ExportIcon />
                <span>Export JSON</span>
              </button>
              <div className="ws-menu-sep" role="separator" />
              <div className="ws-menu-label" role="presentation">
                Symbol style
              </div>
              <button
                type="button"
                role="menuitemradio"
                aria-checked={editor.style === "schematic"}
                className={`ws-menu-item${editor.style === "schematic" ? " is-active" : ""}`}
                onClick={() => {
                  editor.setStyle("schematic");
                  setMenu(null);
                }}
              >
                <span>Schematic</span>
              </button>
              <button
                type="button"
                role="menuitemradio"
                aria-checked={editor.style === "card"}
                className={`ws-menu-item${editor.style === "card" ? " is-active" : ""}`}
                onClick={() => {
                  editor.setStyle("card");
                  setMenu(null);
                }}
              >
                <span>Card</span>
              </button>
              <div className="ws-menu-sep" role="separator" />
              <button
                type="button"
                role="menuitem"
                className={`ws-menu-item is-danger${confirmClear ? " is-armed" : ""}`}
                disabled={readOnly}
                onClick={() => {
                  if (!confirmClear) {
                    setConfirmClear(true);
                    return;
                  }
                  if (onClear) onClear(); else editor.clearDiagram();
                  setMenu(null);
                }}
              >
                <TrashIcon />
                <span>{confirmClear ? "Confirm clear canvas" : "Clear canvas"}</span>
              </button>
            </div>
          ) : null}
        </div>
      </div>

      {menu === null ? null : (
        <button
          type="button"
          className="ws-menu-backdrop"
          aria-label="Close menu"
          tabIndex={-1}
          onClick={() => setMenu(null)}
          onContextMenu={(event) => {
            event.preventDefault();
            setMenu(null);
          }}
        />
      )}
    </div>
  );
}

/** 画布左上角的层级面包屑：当前 scope 路径 + 返回上一层的入口。 */
export function ScopeBreadcrumb({ editor }: { editor: BlockEditor }): JSX.Element {
  return (
    <nav className="ws-breadcrumb" aria-label="Scope">
      <button
        type="button"
        className={`ws-breadcrumb-item${editor.scopeId === null ? " is-current" : ""}`}
        onClick={() => editor.setScope(null)}
      >
        Root
      </button>
      {editor.scopePath.map((block) => (
        <span key={block.id} className="ws-breadcrumb-item-wrap">
          <span className="ws-breadcrumb-sep" aria-hidden="true">
            /
          </span>
          <button
            type="button"
            className={`ws-breadcrumb-item${editor.scopeId === block.id ? " is-current" : ""}`}
            onClick={() => editor.setScope(block.id)}
          >
            {block.name}
          </button>
        </span>
      ))}
      {editor.scopeId === null ? null : (
        <button
          type="button"
          className="ws-breadcrumb-up"
          title="Back to the parent scope"
          onClick={() => {
            const parent = editor.scopePath[editor.scopePath.length - 2];
            editor.setScope(parent?.id ?? null);
          }}
        >
          ↑
        </button>
      )}
    </nav>
  );
}
