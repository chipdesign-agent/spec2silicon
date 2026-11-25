/**
 * 全屏画布工作台：工具条 + 语义树 + 画布 + 检查器/问题 + 状态栏。
 *
 * 结构权威是用户画在本机浏览器里的图；这里不读 run 证据、不执行任何东西，
 * 保存只写草稿存储（IndexedDB → localStorage → 内存降级）。
 */
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { ThemeControl, useConsoleCommands } from "../components/ConsoleCommands";
import { AiPanel } from "../components/blockdiagram/AiPanel";
import { BlockCanvas } from "../components/blockdiagram/BlockCanvas";
import { BlockInspector } from "../components/blockdiagram/BlockInspector";
import { CanvasToolbar } from "../components/blockdiagram/CanvasToolbar";
import { CommandPalette, type PaletteCommand } from "../components/blockdiagram/CommandPalette";
import { IssuePanel } from "../components/blockdiagram/IssuePanel";
import { SemanticTree } from "../components/blockdiagram/SemanticTree";
import { DESIGN_IDS, useBlockEditor, type DesignId, type SaveState } from "../components/blockdiagram/useBlockEditor";
import { triggerDownload } from "../lib/download";
import { MODULE_LIBRARY, type ModuleKind } from "../lib/rtlDesign";

const SAVE_LABEL: Record<SaveState, string> = {
  loading: "loading draft…",
  saved: "draft saved",
  saving: "saving…",
  dirty: "unsaved changes",
  error: "save failed",
};

function parseDesign(value: string | null): DesignId {
  return value !== null && (DESIGN_IDS as readonly string[]).includes(value) ? (value as DesignId) : "fifo";
}

export function BlocksPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const editor = useBlockEditor(parseDesign(params.get("design")));
  // 工具条/右键菜单的 "Ask AI" 自增；右侧面板收到新值后把焦点送到提问框。
  const [aiFocus, setAiFocus] = useState(0);
  const askAi = (): void => setAiFocus((value) => value + 1);
  // 语义树折叠为图标栏，把宽度腾给画布。
  const [treeCollapsed, setTreeCollapsed] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const consoleCommands = useConsoleCommands();
  const exitToConsole = (): void => {
    void navigate("/");
  };

  useEffect(() => {
    if (params.get("design") === editor.design) {
      return;
    }
    const next = new URLSearchParams(params);
    next.set("design", editor.design);
    setParams(next, { replace: true });
  }, [editor.design, params, setParams]);

  const saveClass = editor.saveState === "error" ? "badge badge-bad" : editor.saveState === "saved" ? "badge badge-ok" : "badge badge-muted";

  // 命令面板只做分发：每个命令等同于工具条上的一次点击，不改请求体。
  const commands = useMemo<PaletteCommand[]>(() => {
    const list: PaletteCommand[] = [
      { id: "fit", label: "Fit to content", hint: "F", run: () => editor.fitToContent() },
      { id: "layout", label: "Auto layout", run: () => void editor.runLayout() },
      { id: "zoom-in", label: "Zoom in", hint: "Ctrl +", run: () => editor.zoomBy(1.2) },
      { id: "zoom-out", label: "Zoom out", hint: "Ctrl -", run: () => editor.zoomBy(1 / 1.2) },
    ];
    for (const entry of MODULE_LIBRARY) {
      list.push({
        id: `add-${entry.kind}`,
        label: `Add ${entry.label} block`,
        keywords: `${entry.kind} new insert`,
        run: () => editor.addBlock(entry.kind as ModuleKind),
      });
    }
    list.push(
      { id: "add-input", label: "Add input pin", keywords: "io port", run: () => editor.addBlock("io", "input") },
      { id: "add-output", label: "Add output pin", keywords: "io port", run: () => editor.addBlock("io", "output") },
      {
        id: "grid",
        label: editor.showGrid ? "Hide grid" : "Show grid",
        keywords: "background dots",
        run: () => editor.setShowGrid(!editor.showGrid),
      },
      {
        id: "net-names",
        label: editor.showNetNames ? "Hide net names" : "Show net names",
        keywords: "labels wires",
        run: () => editor.setShowNetNames(!editor.showNetNames),
      },
      { id: "style-schematic", label: "Symbol style: schematic", run: () => editor.setStyle("schematic") },
      { id: "style-card", label: "Symbol style: card", run: () => editor.setStyle("card") },
      {
        id: "tree",
        label: treeCollapsed ? "Expand semantic tree" : "Collapse semantic tree",
        keywords: "rail sidebar",
        run: () => setTreeCollapsed((value) => !value),
      },
      { id: "ask-ai", label: "Ask AI about the selection", keywords: "review prompt", run: askAi },
      {
        id: "export",
        label: "Export JSON",
        keywords: "download save",
        run: () =>
          triggerDownload(new Blob([editor.exportJson()], { type: "application/json" }), `rtl-canvas-${editor.design}.json`),
      },
    );
    return list;
  }, [editor, treeCollapsed]);

  return (
    <div className="blocks-page">
      <CanvasToolbar editor={editor} onAskAi={askAi} />
      <div className={`blocks-body${treeCollapsed ? " blocks-body-tree-collapsed" : ""}`}>
        <aside
          className={`blocks-rail blocks-rail-left${treeCollapsed ? " blocks-rail-collapsed" : ""}`}
          aria-label="Semantic tree"
        >
          <SemanticTree
            editor={editor}
            collapsed={treeCollapsed}
            onToggleCollapse={() => setTreeCollapsed((value) => !value)}
          />
        </aside>
        <section className="blocks-stage" aria-label="Diagram canvas">
          <BlockCanvas
            editor={editor}
            onAskAi={askAi}
            onExit={exitToConsole}
            onCommandPalette={() => setPaletteOpen(true)}
          />
          {editor.notice === null ? null : (
            <div className="blocks-notice" role="status">
              <span>{editor.notice}</span>
              <button type="button" className="link-button" onClick={() => editor.dismissNotice()}>
                ×
              </button>
            </div>
          )}
        </section>
        <aside className="blocks-rail blocks-rail-right" aria-label="Inspector and issues">
          <BlockInspector editor={editor} />
          <AiPanel editor={editor} focusSignal={aiFocus} />
          <IssuePanel editor={editor} />
        </aside>
      </div>
      {paletteOpen ? <CommandPalette commands={[...commands, ...consoleCommands]} onClose={() => setPaletteOpen(false)} /> : null}
      <footer className="blocks-status">
        <span className={saveClass}>{SAVE_LABEL[editor.saveState]}</span>
        <span className="muted">
          {editor.blocks.length} blocks · {editor.nets.length} nets in scope · draft: {editor.draftSource}
        </span>
        <span className="muted">
          {editor.saveError === null ? "Draft stays in this browser; nothing is uploaded or executed." : editor.saveError}
        </span>
        <ThemeControl />
        <span className="muted blocks-status-zoom">{editor.zoomPercent}%</span>
      </footer>
    </div>
  );
}
