/** Design Workspace 内部页签；所有面板共享同一个 Draft 与 CAS 版本。 */
import { useId, useState, type KeyboardEvent, type ReactNode } from "react";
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
}

export function DesignWorkspace(props: DesignWorkspaceProps) {
  const [params, setParams] = useSearchParams();
  const id = useId();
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
  return (
    <section className="design-workspace" aria-labelledby="design-workspace-title">
      <header className="design-workspace-header">
        <div>
          <p className="eyebrow">{props.design.design_key}</p>
          <h1 id="design-workspace-title">{props.design.display_name}</h1>
          <p className="muted">Server draft v{props.savedVersion} · {props.dirty ? "Unsaved local edits" : "Saved"}</p>
        </div>
        <div className="row wrap design-actions">
          <button type="button" className="button" disabled={!props.canManage || !props.dirty || props.conflict || props.busy} onClick={props.onSave}>Save server draft</button>
          <button type="button" className="button button-primary" disabled={!props.canManage || props.dirty || props.conflict || props.busy} onClick={props.onCommit}>Commit revision</button>
          <Link className="button" to={`${props.root}/designs/${props.design.design_id}/verify`}>Verify</Link>
        </div>
      </header>
      <div role="tablist" aria-label="Design workspace" className="design-tabs">
        {TABS.map((tab, index) => (
          <button
            key={tab}
            id={`${id}-${tab}`}
            type="button"
            role="tab"
            aria-selected={active === tab}
            aria-controls={`${id}-${tab}-panel`}
            tabIndex={active === tab ? 0 : -1}
            onClick={() => select(tab)}
            onKeyDown={(event) => onTabKey(event, index)}
          >
            {tab === "design" ? "Design" : tab === "revisions" ? "Revisions" : tab === "verification" ? "Verification" : "Runs"}
          </button>
        ))}
      </div>
      <div id={`${id}-design-panel`} role="tabpanel" aria-labelledby={`${id}-design`} hidden={active !== "design"}>{props.designPanel}</div>
      {visited.includes("revisions") ? <div id={`${id}-revisions-panel`} role="tabpanel" aria-labelledby={`${id}-revisions`} hidden={active !== "revisions"}>{props.revisionsPanel}</div> : null}
      {visited.includes("verification") ? <div id={`${id}-verification-panel`} role="tabpanel" aria-labelledby={`${id}-verification`} hidden={active !== "verification"}>{props.verificationPanel}</div> : null}
      {visited.includes("runs") ? <div id={`${id}-runs-panel`} role="tabpanel" aria-labelledby={`${id}-runs`} hidden={active !== "runs"}>{props.runsPanel}</div> : null}
    </section>
  );
}
