/**
 * 工作区顶栏：第一层是工程工作流导航（Design / Verify / Reports），
 * 只放真实存在的入口；RTL 与 Synthesis 在本仓库没有可跳转的页面，不摆死 Tab。
 *
 * 左侧是工程切换（真实的设计模板选择）与草稿保存状态，右侧是主题与控制台返回。
 */
import { Link } from "react-router-dom";

import { ThemeControl } from "../ConsoleCommands";
import { DESIGN_IDS, type BlockEditor, type DesignId, type SaveState } from "./useBlockEditor";
import { CheckIcon, ErrorIcon, PanelLeftIcon } from "./icons";

const SAVE_LABEL: Record<SaveState, string> = {
  loading: "loading draft…",
  saved: "draft saved",
  saving: "saving…",
  dirty: "unsaved changes",
  error: "save failed",
};

// 三个入口都指向真实路由：Design 回到 RTL 画布，Verify 进入新建 run 的表单，
// Reports 是产物列表。不要指向 /canvas/local —— 那条路径没有路由。
const WORKSPACES = [
  { id: "design", label: "Design", to: "/canvas", active: true },
  { id: "verify", label: "Verify", to: "/runs/new", active: false },
  { id: "reports", label: "Reports", to: "/artifacts", active: false },
] as const;

function isDesignId(value: string): value is DesignId {
  return (DESIGN_IDS as readonly string[]).includes(value);
}

interface WorkspaceTopBarProps {
  editor: BlockEditor;
  onExit: () => void;
}

export function WorkspaceTopBar({ editor, onExit }: WorkspaceTopBarProps): JSX.Element {
  const saveTone =
    editor.saveState === "error" ? "is-bad" : editor.saveState === "saved" ? "is-ok" : "is-muted";

  return (
    <header className="ws-topbar">
      <div className="ws-topbar-left">
        <Link className="ws-brand" to="/" title="Back to the console" aria-label="Back to console">
          <PanelLeftIcon size={14} />
          <span>RTL Workspace</span>
        </Link>
        <label className="ws-project">
          <span className="ws-project-label">Project</span>
          <select
            aria-label="Design"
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
        <span className={`ws-save ${saveTone}`} role="status" title={editor.saveError ?? "Draft is stored in this browser"}>
          {editor.saveState === "error" ? <ErrorIcon size={12} /> : <CheckIcon size={12} />}
          {SAVE_LABEL[editor.saveState]}
        </span>
      </div>

      <nav className="ws-nav" aria-label="Workspaces">
        {WORKSPACES.map((entry) =>
          entry.active ? (
            <span key={entry.id} className="ws-nav-item is-active" aria-current="page">
              {entry.label}
            </span>
          ) : (
            <Link key={entry.id} className="ws-nav-item" to={entry.to} title={`Open ${entry.label}`}>
              {entry.label}
            </Link>
          ),
        )}
      </nav>

      <div className="ws-topbar-right">
        <ThemeControl />
        <button type="button" className="button small" onClick={onExit} title="Leave the canvas (Esc)">
          Console
        </button>
      </div>
    </header>
  );
}
