import { Fragment, useState } from "react";
import { Link } from "react-router-dom";

import type { EnterpriseClient, SpaceRefV3 } from "../../api/enterprise";
import { ORFS_ACTIVE_STATUSES } from "../../api/orfs";
import type { DesignTimelineRunView, WorkspaceClient } from "../../api/workspace";
import { CapabilityNotice } from "../CapabilityNotice";
import { PhysicalDesignView } from "../orfs/PhysicalDesignView";
import { ReportView } from "../reports/ReportView";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";

function href(root: string, run: DesignTimelineRunView): string {
  return run.run_kind === "verification"
    ? `${root}/runs/${encodeURIComponent(run.run_id)}`
    : `${root}/designs/${encodeURIComponent(run.design_id)}/implementation?run=${encodeURIComponent(run.run_id)}`;
}

export function DesignRunHistoryDock({ api, client, scope, root, designId, onSelectRun, onOpenFlow }: {
  api: WorkspaceClient;
  client: EnterpriseClient;
  scope: SpaceRefV3;
  root: string;
  designId: string;
  onSelectRun?: (run: DesignTimelineRunView) => void;
  onOpenFlow?: (tab: "simulation" | "synthesis") => void;
}): JSX.Element {
  const [selected, setSelected] = useState<DesignTimelineRunView | null>(null);
  const history = useAbortableLoad(
    (signal) => api.designTimeline(designId, { limit: 20, order: "newest" }, signal),
    [api, designId],
  );
  const logical = useAbortableLoad(
    (signal) => selected?.run_kind === "verification" ? api.run(selected.run_id, signal) : Promise.resolve(null),
    [api, selected?.run_id, selected?.run_kind],
  );
  const physical = useAbortableLoad(
    (signal) => selected?.run_kind === "implementation" ? api.orfsRun(selected.run_id, signal) : Promise.resolve(null),
    [api, selected?.run_id, selected?.run_kind],
  );
  const items = history.data?.items ?? [];
  return <section className="ws-run-history" aria-label="Recent design runs">
    <div className="row wrap">
      <p className="ws-dock-subtitle">Recent runs · verification, simulation and ORFS</p>
      <button type="button" className="button small" onClick={history.refresh} disabled={history.loading}>Refresh</button>
      <Link className="button small" to={`${root}/designs/${encodeURIComponent(designId)}/runs`}>Full timeline</Link>
    </div>
    <p className="muted">Each row is pinned to its committed revision. Unsaved canvas edits are not run evidence.</p>
    <CapabilityNotice error={history.error} onRetry={history.refresh} capability="Run history" />
    {history.loading && !history.data ? <p role="status" className="muted">Loading recent runs…</p> : null}
    {history.data && items.length === 0 ? <p className="muted">No runs are recorded for this design.</p> : null}
    {items.length ? <div className="table-scroll"><table className="data-table run-table">
      <thead><tr><th>Run</th><th>Flow</th><th>Revision</th><th>State</th><th>Submitted</th><th>Result</th></tr></thead>
      <tbody>{items.map((run) => <tr key={`${run.run_kind}:${run.run_id}`}>
        <td><button type="button" className="ws-run-history-select" aria-pressed={selected?.run_id === run.run_id}
          onClick={() => { setSelected(run); onSelectRun?.(run); }}><code>{run.run_id}</code></button></td>
        <td>{run.flow}</td><td><code>{run.design_revision_id}</code></td>
        <td><span className={`state-badge state-${run.state.toLowerCase()}`}>{run.state}</span></td>
        <td>{new Date(run.created_at).toLocaleString()}</td>
        <td>{run.result_available ? <Link to={href(root, run)}>{run.run_kind === "verification" ? "Full report" : "Full physical view"}</Link> : "—"}</td>
      </tr>)}</tbody>
    </table></div> : null}
    {selected ? <section className="ws-run-history-detail" aria-label={`Run detail ${selected.run_id}`}>
      <header className="row wrap"><div><h3>Selected run</h3><p className="muted"><code>{selected.run_id}</code> · {selected.flow} · revision <code>{selected.design_revision_id}</code></p></div>
        <button type="button" className="button small" onClick={() => onOpenFlow?.("simulation")}>Verify this revision</button>
        <button type="button" className="button small" onClick={() => onOpenFlow?.("synthesis")}>Run physical flow on this revision</button>
        <Link className="button small" to={href(root, selected)}>Open full view</Link>
        <button type="button" className="button small" onClick={() => { logical.refresh(); physical.refresh(); }}
          disabled={logical.loading || physical.loading}>Refresh result</button>
      </header>
      {selected.run_kind === "verification" ? <>
        <CapabilityNotice error={logical.error} onRetry={logical.refresh} capability="Run report" />
        {logical.loading && !logical.data ? <p role="status">Loading run evidence…</p> : null}
        {logical.data ? <ReportView api={api} client={client} scope={scope} root={root} id={selected.run_id}
          detail={logical.data} pinnedVersion={null} report onRefresh={logical.refresh} /> : null}
      </> : <>
        <CapabilityNotice error={physical.error} onRetry={physical.refresh} capability="Physical design result" />
        {physical.loading && !physical.data ? <p role="status">Loading physical design report…</p> : null}
        {physical.data ? <>
          <dl className="ws-run-history-summary">
            <dt>Status</dt><dd>{physical.data.status}</dd><dt>Platform</dt><dd>{physical.data.platform}</dd>
            <dt>Top module</dt><dd>{physical.data.topModule}</dd><dt>Signoff</dt><dd>{physical.data.report?.signoff === true ? "Yes" : "No"}</dd>
            {physical.data.report?.ppa ? Object.entries(physical.data.report.ppa).filter(([, value]) => value !== null).map(([key, value]) =>
              <Fragment key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{String(value)}</dd></Fragment>) : null}
          </dl>
          <PhysicalDesignView api={api} runId={physical.data.runId} artifacts={physical.data.report?.artifacts ?? null}
            pending={ORFS_ACTIVE_STATUSES.has(physical.data.status)} />
        </> : null}
      </>}
    </section> : null}
    {history.data && history.data.total > items.length ? <p className="muted">Showing the latest {items.length} of {history.data.total}; the full timeline supports filters and pagination.</p> : null}
  </section>;
}
