import { useState } from "react";
import { Link } from "react-router-dom";
import type { LogicalRunView, WorkspaceClient } from "../../api/workspace";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { loadManifest, type ManifestValue } from "../../lib/reportEvidence";
import { triggerDownload } from "../../lib/download";
import { CapabilityNotice } from "../CapabilityNotice";

export function manifestFacts(value: ManifestValue): Map<string, string> {
  const facts = new Map<string, string>([
    ["Published state", value.state], ["Design", value.run.design_id], ["Revision", value.run.design_revision_id],
    ["Snapshot", value.run.snapshot_hash], ["Binding", value.run.binding_checksum], ["Workflow", value.run.workflow_sha256],
    ["Runtime", `${value.run.spec.runtime_profile}@${value.run.spec.runtime_profile_version}`],
  ]);
  for (const stage of value.stages) {
    facts.set(`${stage.stage_id} / State`, stage.state);
    const p = stage.publication;
    if (p?.simulation) for (const [key, n] of Object.entries(p.simulation.counts)) facts.set(`${stage.stage_id} / ${key}`, String(n));
    if (p?.lint) { facts.set(`${stage.stage_id} / errors`, String(p.lint.errors)); facts.set(`${stage.stage_id} / warnings`, String(p.lint.warnings)); }
    if (p?.advanced) for (const [key, n] of Object.entries(p.advanced.metrics)) {
      if (typeof n === "number") facts.set(`${stage.stage_id} / ${key}`, String(n));
      else for (const [child, v] of Object.entries(n)) facts.set(`${stage.stage_id} / ${key}.${child}`, String(v));
    }
  }
  return facts;
}

export function ReportComparison({ api, runs, root }: { api: WorkspaceClient; runs: readonly LogicalRunView[]; root: string }) {
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [selection, setSelection] = useState<[LogicalRunView, LogicalRunView] | null>(null);
  const options = runs.filter((run) => run.manifest);
  return <details className="panel"><summary>Compare pinned reports</summary><div className="stack">
    <p>Compare two published manifests from the loaded workspace list. This read-only comparison is not a regression verdict.</p>
    <div className="row wrap">{([ ["Left report", left, setLeft], ["Right report", right, setRight] ] as const).map(([label, value, update]) =>
      <label key={label}>{label} <select value={value} onChange={(e) => { update(e.target.value); setSelection(null); }}><option value="">Choose a report</option>
        {options.map((run) => <option key={run.run_id} value={run.run_id}>{run.run_id} · v{run.manifest!.version}</option>)}</select></label>)}
      <button type="button" disabled={!left || !right || left === right} onClick={() => {
        const a = options.find((r) => r.run_id === left), b = options.find((r) => r.run_id === right);
        if (a && b) setSelection([a, b]);
      }}>Compare evidence</button></div>
    {selection ? <ComparisonEvidence key={selection.map((r) => `${r.run_id}:${r.manifest!.version}:${r.manifest!.checksum}`).join("/")} api={api} selected={selection} root={root} /> : null}
  </div></details>;
}

function ComparisonEvidence({ api, selected, root }: { api: WorkspaceClient; selected: [LogicalRunView, LogicalRunView]; root: string }) {
  const data = useAbortableLoad((signal) => Promise.all(selected.map((run) =>
    loadManifest(api, run.scope, run.run_id, run.manifest!.version, signal, run.manifest!.checksum))), [api, selected]);
  const [onlyDifferences, setOnlyDifferences] = useState(false);
  const left = data.data?.[0], right = data.data?.[1];
  const a = left ? manifestFacts(left.value) : new Map<string, string>();
  const b = right ? manifestFacts(right.value) : new Map<string, string>();
  const keys = [...new Set([...a.keys(), ...b.keys()])];
  const rows = keys.map((key) => ({ field: key, left: a.get(key) ?? "Not published", right: b.get(key) ?? "Not published" }));
  return <section className="stack" aria-label="Pinned report comparison">
    <CapabilityNotice error={data.error} onRetry={data.refresh} capability="Report comparison" />
    {data.loading ? <p role="status">Loading and verifying both manifests…</p> : null}
    {left && right && !data.loading && !data.error ? <>
      <p className="muted">Comparability is not certified: tests, constraints, toolchain, runtime and revision can differ. Missing values stay unknown; no improvement or regression is inferred.</p>
      <div className="row wrap">{selected.map((run, i) => <Link key={run.run_id} to={`${root}/reports/${run.run_id}?manifest=${run.manifest!.version}`}>{i === 0 ? "Left" : "Right"}: {run.run_id} · Manifest v{run.manifest!.version}</Link>)}</div>
      <label><input type="checkbox" checked={onlyDifferences} onChange={(e) => setOnlyDifferences(e.target.checked)} /> Differences only</label>
      <button type="button" onClick={() => triggerDownload(new Blob([JSON.stringify({ schema_version: 1, kind: "client_manifest_comparison", regression_verdict: null,
        sources: selected.map((run, i) => ({ run_id: run.run_id, manifest_version: run.manifest!.version, checksum: data.data![i]!.file.checksum })), rows }, null, 2)], { type: "application/json" }), "report-comparison.json")}>Export evidence comparison JSON</button>
      <div className="table-scroll"><table className="data-table"><caption>Pinned manifest facts</caption><thead><tr><th>Field</th><th>Left</th><th>Right</th><th>Difference</th></tr></thead>
        <tbody>{rows.filter((row) => !onlyDifferences || row.left !== row.right).map((row) => <tr key={row.field}><td>{row.field}</td><td>{row.left}</td><td>{row.right}</td><td>{row.left === row.right ? "Same" : "Different"}</td></tr>)}</tbody></table></div>
    </> : null}
  </section>;
}
