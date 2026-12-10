import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import type { DesignSummary, LogicalRunView, WorkspaceClient } from "../../api/workspace";
import { ReportComparison } from "./ReportComparison";

export interface ReportsListProps {
  runs: readonly LogicalRunView[];
  recentResults: readonly LogicalRunView[];
  designs: readonly DesignSummary[];
  root: string;
  api?: WorkspaceClient;
}

export function ReportsList({ runs, recentResults, designs, root, api }: ReportsListProps) {
  const [query, setQuery] = useState("");
  const [state, setState] = useState("");
  const [oldest, setOldest] = useState(false);
  const published = useMemo(() => {
    const unique = new Map<string, LogicalRunView>();
    for (const run of [...recentResults, ...runs]) {
      if (run.manifest) unique.set(run.run_id, run);
    }
    return Array.from(unique.values()).sort((left, right) =>
      Date.parse(right.created_at) - Date.parse(left.created_at) || left.run_id.localeCompare(right.run_id));
  }, [recentResults, runs]);
  const designNames = useMemo(() => new Map(designs.map((design) => [design.design_id, design])), [designs]);

  const visible = published.filter((run) => (!state || run.state === state) && [run.run_id, run.design_id, run.design_revision_id,
    run.workflow_id, designNames.get(run.design_id)?.display_name].some((value) => value?.toLowerCase().includes(query.toLowerCase())));
  if (oldest) visible.reverse();
  return <div className="stack">
    <div className="row wrap"><label>Search reports <input value={query} onChange={(e) => setQuery(e.target.value)} /></label>
      <label>Report run state <select value={state} onChange={(e) => setState(e.target.value)}><option value="">All states</option>
        {[...new Set(published.map((run) => run.state))].sort().map((value) => <option key={value}>{value}</option>)}</select></label>
      <label><input type="checkbox" checked={oldest} onChange={(e) => setOldest(e.target.checked)} /> Oldest first</label></div>
    <p className="muted">Search, state filtering and sorting apply only to loaded reports.</p>
    {api ? <ReportComparison api={api} runs={published} root={root} /> : null}
    <p className="muted" role="status">Showing {visible.length} published reports from {runs.length} loaded runs.
      {" "}At most 100 recent runs are loaded; this is not a complete historical index.</p>
    {!visible.length ? <section className="panel empty-state stack"><h2>{published.length ? "No matching reports" : "No published reports"}</h2>
      <p className="muted">A report appears only after the service publishes an authoritative manifest for a run.</p></section> :
      <div className="table-scroll"><table className="data-table report-table">
        <caption>Published reports in the current workspace</caption>
        <thead><tr><th>Run</th><th>Design</th><th>Revision</th><th>Workflow / Plan</th><th>State</th><th>Manifest</th><th>Submitted at</th></tr></thead>
        <tbody>{visible.map((run) => {
          const design = designNames.get(run.design_id);
          const submitted = new Date(run.created_at);
          return <tr key={run.run_id}>
            <td><Link to={`${root}/reports/${run.run_id}?manifest=${run.manifest!.version}`}><code>{run.run_id}</code></Link></td>
            <td>{design ? <Link to={`${root}/designs/${design.design_id}/canvas`}>{design.display_name}<small><code>{design.design_key}</code></small></Link> : <code>{run.design_id}</code>}</td>
            <td><code>{run.design_revision_id}</code></td>
            <td>{run.workflow_id}@{run.workflow_version}{run.verification_plan_version ? <small>Plan v{run.verification_plan_version}</small> : null}</td>
            <td><span className={`state-badge state-${run.state.toLowerCase()}`}>{run.state}</span></td>
            <td><Link to={`${root}/reports/${run.run_id}?manifest=${run.manifest!.version}`}>Manifest v{run.manifest!.version}</Link></td>
            <td>{Number.isFinite(submitted.getTime()) ? submitted.toLocaleString() : "Not available"}</td>
          </tr>;
        })}</tbody>
      </table></div>}
  </div>;
}
