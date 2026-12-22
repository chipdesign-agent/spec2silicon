/** Design Workspace 内部页签；所有面板共享同一个 Draft 与 CAS 版本。 */
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";

import type { DesignDetail } from "../../api/workspace";

const TABS = ["design", "revisions", "verification", "runs"] as const;
type DesignTab = typeof TABS[number];

export interface DesignWorkspaceProps {
  design: DesignDetail;
  root: string;
  savedVersion: number;
  dirty: boolean;
  canManage: boolean;
  busy: boolean;
  conflict: boolean;
  onSave: () => void;
  onCommit: () => void;
  designPanel: ReactNode;
  revisionsPanel: ReactNode;
  verificationPanel: ReactNode;
  runsPanel: ReactNode;
  immersiveCanvas?: boolean;
  compact?: boolean;
  editorControls?: ReactNode;
}

export function DesignWorkspace(props: DesignWorkspaceProps) {
  const [params, setParams] = useSearchParams();
  const id = useId();
  const workspaceRef = useRef<HTMLElement>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [fullscreenError, setFullscreenError] = useState(false);
  useEffect(() => {
    const sync = () => setFullscreen(document.fullscreenElement === workspaceRef.current);
    document.addEventListener("fullscreenchange", sync);
    return () => document.removeEventListener("fullscreenchange", sync);
  }, []);
  async function toggleFullscreen() {
    setFullscreenError(false);
    try {
      if (document.fullscreenElement === workspaceRef.current) await document.exitFullscreen();
      else await workspaceRef.current?.requestFullscreen();
    } catch {
      setFullscreenError(true);
    }
  }
  const requested = params.get("tab");
  const active: DesignTab = TABS.includes(requested as DesignTab) ? requested as DesignTab
    : params.has("task") && params.has("plan") ? "verification" : "design";
  const [visited, setVisited] = useState<DesignTab[]>([active]);
  function select(tab: DesignTab) {
    const next = new URLSearchParams(params);
    next.set("tab", tab);
    setVisited((current) => current.includes(tab) ? current : [...current, tab]);
    setParams(next, { replace: true });
  }
  function onTabKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const delta = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!delta) return;
    event.preventDefault();
    const next = TABS[(index + delta + TABS.length) % TABS.length]!;
    select(next);
    document.getElementById(`${id}-${next}`)?.focus();
  }
  const tabs = <div role="tablist" aria-label="Design workspace" className="design-tabs">
    {TABS.map((tab, index) => (
      <button key={tab} id={`${id}-${tab}`} type="button" role="tab" aria-selected={active === tab}
        aria-controls={`${id}-${tab}-panel`} tabIndex={active === tab ? 0 : -1}
        onClick={() => select(tab)} onKeyDown={(event) => onTabKey(event, index)}>
        {tab === "design" ? "Design" : tab === "revisions" ? "Revisions" : tab === "verification" ? "Verification" : "Runs"}
      </button>
    ))}
  </div>;
  return (
    <section ref={workspaceRef} className={`design-workspace${props.immersiveCanvas ? " design-workspace-immersive" : ""}${props.compact ? " design-workspace-compact" : ""}`} aria-labelledby="design-workspace-title">
      <header className="design-workspace-header">
        <div className="design-document-title">
          <p className="eyebrow">{props.design.design_key}</p>
          <h1 id="design-workspace-title">{props.design.display_name}</h1>
          <p className="muted">Server draft v{props.savedVersion} · {props.dirty ? "Unsaved local edits" : "Saved"}</p>
        </div>
        {props.compact ? tabs : null}
        {props.compact && active === "design" ? props.editorControls : null}
        <div className="row wrap design-actions">
          {props.compact ? <button type="button" className="button canvas-fullscreen-button" aria-label={fullscreen ? "Exit fullscreen" : "Enter fullscreen"}
            title={fullscreen ? "Exit fullscreen" : "Enter fullscreen"} aria-pressed={fullscreen}
            disabled={!document.fullscreenEnabled} onClick={() => void toggleFullscreen()}>
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              {fullscreen ? <path d="M9 3v6H3m18 0h-6V3M3 15h6v6m6 0v-6h6" /> : <path d="M9 3H3v6m12-6h6v6M3 15v6h6m12-6v6h-6" />}
            </svg>
          </button> : null}
          <button type="button" className="button" disabled={!props.canManage || !props.dirty || props.conflict || props.busy} onClick={props.onSave}>Save server draft</button>
          <button type="button" className="button button-primary" disabled={!props.canManage || props.dirty || props.conflict || props.busy} onClick={props.onCommit}>Commit revision</button>
          <Link className="button" to={`${props.root}/designs/${props.design.design_id}/verify`}>Verify</Link>
        </div>
      </header>
      {fullscreenError ? <p role="status" className="muted">Fullscreen is unavailable in this browser.</p> : null}
      {props.compact ? null : tabs}
      <div id={`${id}-design-panel`} role="tabpanel" aria-labelledby={`${id}-design`} hidden={active !== "design"}>{props.designPanel}</div>
      {visited.includes("revisions") ? <div id={`${id}-revisions-panel`} role="tabpanel" aria-labelledby={`${id}-revisions`} hidden={active !== "revisions"}>{props.revisionsPanel}</div> : null}
      {visited.includes("verification") ? <div id={`${id}-verification-panel`} role="tabpanel" aria-labelledby={`${id}-verification`} hidden={active !== "verification"}>{props.verificationPanel}</div> : null}
      {visited.includes("runs") ? <div id={`${id}-runs-panel`} role="tabpanel" aria-labelledby={`${id}-runs`} hidden={active !== "runs"}>{props.runsPanel}</div> : null}
    </section>
  );
}
