import { useState } from "react";
import { Link } from "react-router-dom";
import type { SpaceRefV3 } from "../../api/enterprise";
import type { ReportItem, WorkspaceClient } from "../../api/workspace";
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

export function ReportComparison({ api, scope, reports, root }: {
  api: WorkspaceClient; scope: SpaceRefV3; reports: readonly ReportItem[]; root: string;
}) {
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [selection, setSelection] = useState<[ReportItem, ReportItem] | null>(null);
  return <details className="reports-compare"><summary>Compare pinned reports</summary><div className="stack">
    <p>Compare two published manifests from the reports loaded on this page. This read-only comparison is not a regression verdict.</p>
    <div className="row wrap">{([ ["Left report", left, setLeft], ["Right report", right, setRight] ] as const).map(([label, value, update]) =>
      <label key={label}>{label} <select value={value} onChange={(e) => { update(e.target.value); setSelection(null); }}><option value="">Choose a report</option>
        {reports.map((report) => <option key={report.run_id} value={report.run_id}>{report.run_id} · v{report.manifest_version}</option>)}</select></label>)}
      <button type="button" disabled={!left || !right || left === right} onClick={() => {
        const a = reports.find((report) => report.run_id === left), b = reports.find((report) => report.run_id === right);
        if (a && b) setSelection([a, b]);
      }}>Compare evidence</button></div>
    {selection ? <ComparisonEvidence key={selection.map((report) => `${report.run_id}:${report.manifest_version}:${report.manifest_checksum}`).join("/")}
      api={api} scope={scope} selected={selection} root={root} /> : null}
  </div></details>;
}

function ComparisonEvidence({ api, scope, selected, root }: {
  api: WorkspaceClient; scope: SpaceRefV3; selected: [ReportItem, ReportItem]; root: string;
}) {
  const data = useAbortableLoad((signal) => Promise.all(selected.map((report) =>
    loadManifest(api, scope, report.run_id, report.manifest_version, signal, report.manifest_checksum))), [api, scope, selected]);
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
      <div className="row wrap">{selected.map((report, i) => <Link key={report.run_id} to={`${root}/reports/${report.run_id}?manifest=${report.manifest_version}`}>{i === 0 ? "Left" : "Right"}: {report.run_id} · Manifest v{report.manifest_version}</Link>)}</div>
      <label><input type="checkbox" checked={onlyDifferences} onChange={(e) => setOnlyDifferences(e.target.checked)} /> Differences only</label>
      <button type="button" onClick={() => triggerDownload(new Blob([JSON.stringify({ schema_version: 1, kind: "client_manifest_comparison", regression_verdict: null,
        sources: selected.map((report, i) => ({ run_id: report.run_id, manifest_version: report.manifest_version, checksum: data.data![i]!.file.checksum })), rows }, null, 2)], { type: "application/json" }), "report-comparison.json")}>Export evidence comparison JSON</button>
      <div className="table-scroll"><table className="data-table"><caption>Pinned manifest facts</caption><thead><tr><th>Field</th><th>Left</th><th>Right</th><th>Difference</th></tr></thead>
        <tbody>{rows.filter((row) => !onlyDifferences || row.left !== row.right).map((row) => <tr key={row.field}><td>{row.field}</td><td>{row.left}</td><td>{row.right}</td><td>{row.left === row.right ? "Same" : "Different"}</td></tr>)}</tbody></table></div>
    </> : null}
    <ServerComparison api={api} selected={selected} />
  </section>;
}

/**
 * 服务端事实对比：只读已登记的清单版本，不下载也不散列字节。
 *
 * 与上面的本地对比并列而非替换：两套口径可能因版本取向不同而不一致，
 * 服务端只给 SAME / DIFFERENT / MISSING，从不宣称可比性，也不给回归结论。
 */
function ServerComparison({ api, selected }: { api: WorkspaceClient; selected: [ReportItem, ReportItem] }) {
  const [left, right] = selected;
  const stable = /^[0-9a-f]{32}$/.test(left.run_id) && /^[0-9a-f]{32}$/.test(right.run_id);
  const result = useAbortableLoad((signal) => stable
    ? api.reportComparison(left.run_id, right.run_id, left.manifest_version, right.manifest_version, signal)
    : Promise.resolve(null),
  [api, left.run_id, right.run_id, left.manifest_version, right.manifest_version, stable]);
  if (!stable) return <p className="muted">Server-side comparison is skipped: these report ids are not stable 32-hex run ids.</p>;
  const view = result.data;
  return <section className="stack server-comparison" aria-label="Server-side report comparison">
    <h4>Server-side fact comparison</h4>
    <CapabilityNotice error={result.error} onRetry={result.refresh} capability="Server report comparison" />
    {result.loading && !view ? <p role="status">Reading both pinned manifests through the service…</p> : null}
    {view ? <>
      <p className="muted">Comparability certified: {String(view.comparability_certified)} · Regression verdict:
        {" "}{view.regression_verdict === null ? "not published" : String(view.regression_verdict)}. Missing values stay unknown.</p>
      <ul className="evidence-refs">{view.sources.map((source, order) => <li key={`${source.run_id}:${source.version}`}>
        <code>{source.run_id}</code> · manifest v{source.version} · <code>{source.checksum}</code>{" · "}{order === 0 ? "left" : "right"}</li>)}</ul>
      <div className="table-scroll"><table className="data-table"><caption>Facts compared by the service</caption>
        <thead><tr><th>Field</th><th>Left</th><th>Right</th><th>Relation</th></tr></thead>
        <tbody>{view.rows.map((row) => <tr key={row.field}><td>{row.field}</td>
          <td>{row.left ?? "Missing"}</td><td>{row.right ?? "Missing"}</td><td>{row.relation}</td></tr>)}</tbody></table></div>
      {!view.rows.length ? <p role="status">The service published no comparable fields for these two manifests.</p> : null}
    </> : null}
  </section>;
}
