import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import type { DownloadedArtifactV3, EnterpriseClient, ResourceRequestV3, SpaceRefV3 } from "../../api/enterprise";
import { ACTIVE_RUNS, type WorkspaceClient } from "../../api/workspace";
import { MAX_VCD_BYTES, parseVcd, type VcdTrace } from "../../lib/vcd";
import { VcdWaveform } from "../VcdWaveform";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useAction } from "../../hooks/useAction";
import { CapabilityNotice } from "../CapabilityNotice";
import { loadManifest, parseResultsXml, PREVIEW_LIMIT, stageDownloads, verifyDownload, type ManifestArtifact, type ManifestStage, type TestcaseReport } from "../../lib/reportEvidence";
import { TestcaseTable } from "./TestcaseTable";
import { ExecutionLogPanel } from "./ExecutionLogPanel";

export type RunDetailData = Awaited<ReturnType<WorkspaceClient["run"]>>;

type Preview = { kind: "vcd"; trace: VcdTrace } | { kind: "schematic"; blob: Blob } | { kind: "xml"; text: string; report: TestcaseReport };

export interface ReportViewProps {
  api: WorkspaceClient;
  client: EnterpriseClient;
  scope: SpaceRefV3;
  root: string;
  id: string;
  detail: RunDetailData;
  pinnedVersion: number | null;
  canManage?: boolean;
  report?: boolean;
  onRefresh: () => void;
}

function saveDownload(file: DownloadedArtifactV3) {
  const url = URL.createObjectURL(file.blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = file.filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function formatResources(resources: ResourceRequestV3) {
  return `${resources.cpus} CPU · ${resources.memory_mib} MiB · ${resources.timeout_s}s`;
}

function ReportStatus({ run, root, id, canManage, report, onCancel, busy }: {
  run: RunDetailData["run"]; root: string; id: string; canManage?: boolean; report?: boolean; onCancel: () => void; busy: boolean;
}) {
  return <section className="panel stack report-status" aria-labelledby="report-status-heading">
    <header className="row wrap"><h2 id="report-status-heading">Status</h2><span className={`state-badge state-${run.state.toLowerCase()}`}>{run.state}</span></header>
    <p>{run.scope.tenant} / {run.scope.project} / {run.scope.workspace}</p>
    <p>Design <Link to={`${root}/designs/${run.design_id}/canvas`}>{run.design_id}</Link> · Revision <Link to={`${root}/designs/${run.design_id}/verify?revision=${encodeURIComponent(run.design_revision_id)}`}>{run.design_revision_id}</Link></p>
    {run.verification_task_id ? <p>Verification Task <Link to={`${root}/designs/${run.design_id}/tasks/${encodeURIComponent(run.verification_task_id)}${run.verification_plan_version_id ? `?plan=${encodeURIComponent(run.verification_plan_version_id)}` : ""}`}>{run.verification_task_id}</Link>
      {run.verification_plan_version ? ` · Plan v${run.verification_plan_version}` : ""}
      {run.verification_plan_version_id ? <> · <code>{run.verification_plan_version_id}</code></> : null}
      {run.verification_plan_checksum ? <> · Plan checksum <code>{run.verification_plan_checksum}</code></> : null}</p> : null}
    <dl className="evidence-grid">
      <dt>Snapshot</dt><dd><code>{run.snapshot_hash}</code></dd>
      <dt>Binding</dt><dd><code>{run.binding_checksum}</code></dd>
      <dt>Workflow</dt><dd>{run.workflow_id}@{run.workflow_version} · <code>{run.workflow_sha256}</code></dd>
      <dt>Runtime</dt><dd>{run.spec.runtime_profile}@{run.spec.runtime_profile_version}</dd>
      <dt>Requested</dt><dd>{formatResources(run.spec.requested_resources)}</dd>
      <dt>Approved</dt><dd>{formatResources(run.spec.approved_resources)}</dd>
      <dt>Submitted</dt><dd>{new Date(run.created_at).toLocaleString()}</dd>
      <dt>Finished</dt><dd>{run.finished_at ? new Date(run.finished_at).toLocaleString() : "Not finished"}</dd>
    </dl>
    <div className="row wrap">
      {run.manifest && !report ? <Link className="button" to={`${root}/reports/${id}?manifest=${run.manifest.version}`}>Open report</Link> : null}
      {report ? <Link className="button" to={`${root}/runs/${id}`}>View current run</Link> : null}
      {canManage !== false && ACTIVE_RUNS.has(run.state) && run.state !== "CANCELING" ? <button type="button" disabled={busy} onClick={onCancel}>Cancel run</button> : null}
    </div>
  </section>;
}

function JobHistory({ api, client, scope, id, jobId, state, canManage, onChange }: {
  api: WorkspaceClient; client: EnterpriseClient; scope: SpaceRefV3; id: string; jobId: string; state: string;
  canManage?: boolean; onChange: () => void;
}) {
  const [opened, setOpened] = useState(false);
  const [callOutput, setCallOutput] = useState<ReactNode>(null);
  const [logExecution, setLogExecution] = useState<string | null>(null);
  const history = useAbortableLoad((signal) => opened ? api.job(id, jobId, signal) : Promise.resolve(null), [api, id, jobId, state, opened]);
  const action = useAction();
  return <details onToggle={(event) => setOpened(event.currentTarget.open)}><summary>Job {jobId}</summary>
    <CapabilityNotice error={history.error || action.error} onRetry={history.refresh} capability="Execution history" />
    {opened && !history.error && history.data ? <>
      <p>Approved: {history.data.job.approved.cpus} CPU · {history.data.job.approved.memory_mib} MiB · {history.data.job.approved.timeout_s}s</p>
      {canManage !== false && history.data.job.state === "FINISHED" && ["FAILED", "BLOCKED", "TIMEOUT", "OOM", "INTERRUPTED", "CANCELED"].includes(history.data.job.outcome ?? "") ?
        <button type="button" disabled={action.busy} onClick={() => void action.perform(() => api.retry(id, jobId), () => { history.refresh(); onChange(); })}>Retry job</button> : null}
      {history.data.attempts.map((attempt) => <details key={attempt.attempt_id}>
        <summary>Attempt {attempt.attempt} · {attempt.outcome ?? attempt.state}{attempt.historical ? " · historical" : ""}</summary>
        <p>{attempt.reason}</p>
        <button type="button" disabled={action.busy} onClick={() => void action.perform(() => api.calls(id, jobId, attempt.attempt_id), (calls) => setCallOutput(<ul>{calls.map((call) =>
          <li key={call.ordinal}>{call.command_key} · {call.timed_out ? "timeout" : `exit ${call.exit_code}`} · {call.duration_s}s · {call.image_id}</li>)}</ul>))}>Load tool executions</button>
        {history.data!.containers.filter((container) => container.attempt === attempt.attempt).map((container) => <div key={container.execution_id}>
          <span>Container execution {container.execution_id}</span>{" "}
          <button type="button" onClick={() => setLogExecution(container.execution_id)}>Load logs</button>{" "}
          <button type="button" disabled={action.busy} onClick={() => void action.perform(() => client.executionMetrics(scope, container.execution_id), (metrics) => setCallOutput(<pre aria-label="Execution metrics">{JSON.stringify(metrics, null, 2)}</pre>))}>Load metrics</button>
        </div>)}
      </details>)}
      <div aria-live="polite">{callOutput}</div>
      {logExecution ? <ExecutionLogPanel key={logExecution} client={client} scope={scope} executionId={logExecution} active={ACTIVE_RUNS.has(state)} /> : null}
    </> : null}
  </details>;
}

function ReportDiagnostics(props: Omit<ReportViewProps, "pinnedVersion" | "report">) {
  return <section className="panel stack" aria-labelledby="report-diagnostics-heading">
    <h2 id="report-diagnostics-heading">Execution &amp; diagnostics</h2>
    {props.detail.stages.length ? <ol className="stage-list">{props.detail.stages.map((stage) => <li key={stage.stage_id}>
      <p><strong>{stage.stage_id}</strong> · {stage.kind} · {stage.state}{stage.reason ? ` · ${stage.reason}` : ""}</p>
      {props.detail.workflow.edges.filter((edge) => edge.downstream_id === stage.stage_id).map((edge) =>
        <p key={edge.input_name}>Input {edge.input_name} ← {edge.upstream_id}.{edge.output_name} ({edge.required ? "required" : "optional"})</p>)}
      {stage.job_id ? <JobHistory api={props.api} client={props.client} scope={props.scope} id={props.id} jobId={stage.job_id}
        state={stage.state} canManage={props.canManage} onChange={props.onRefresh} /> : null}
    </li>)}</ol> : <p className="muted">No workflow stage diagnostics have been published.</p>}
  </section>;
}

function SchematicImage({ blob }: { blob: Blob }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const imageUrl = URL.createObjectURL(blob);
    setUrl(imageUrl);
    return () => URL.revokeObjectURL(imageUrl);
  }, [blob]);
  return url ? <img src={url} alt="Published netlist schematic" style={{ maxWidth: "100%" }} /> : null;
}

function PublishedStage({ api, root, id, version, stage }: { api: WorkspaceClient; root: string; id: string; version: number; stage: ManifestStage }) {
  const action = useAction();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [query, setQuery] = useState("");
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  const publication = stage.publication;
  if (!publication) return <section className="published-stage"><h3>{stage.stage_id} · {stage.state}</h3><p>{stage.reason || "No native evidence was published for this stage."}</p></section>;
  async function load(ref: ManifestArtifact, limit = 64 * 1024 ** 2) {
    if (ref.size_bytes > limit) throw new Error("Artifact exceeds the preview limit. Indexed large-file browsing is not available; download it for local inspection.");
    request.current = new AbortController();
    const signal = request.current.signal;
    const file = await api.artifact(id, version, stage.stage_id, ref.name, signal, limit);
    return verifyDownload(file, ref.checksum, ref.attempt.fence, ref.size_bytes, signal);
  }
  async function open(ref: ManifestArtifact): Promise<Preview> {
    const { blob } = await load(ref, ref.name === "waveform" ? MAX_VCD_BYTES : PREVIEW_LIMIT);
    if (ref.name === "results" || ref.filename === "results.xml") {
      if (blob.size > 16 * 1024 ** 2) throw new Error("results.xml exceeds the preview limit. Download it to inspect locally.");
      const text = await blob.text();
      return { kind: "xml", text, report: parseResultsXml(text, publication!.simulation!.counts) };
    }
    if (ref.name === "waveform") {
      if (blob.size > MAX_VCD_BYTES) throw new Error("Waveform exceeds the preview limit. Download it to inspect locally.");
      const trace = parseVcd(await blob.text());
      if (!trace.signals.length) throw new Error("The published dump contains no readable signals.");
      return { kind: "vcd", trace };
    }
    if (blob.size > 16 * 1024 ** 2) throw new Error("The published schematic exceeds the preview limit.");
    return { kind: "schematic", blob: blob.slice(0, blob.size, "image/svg+xml") };
  }
  return <section className="stack published-stage" aria-labelledby={`stage-${stage.stage_id}`}>
    <h3 id={`stage-${stage.stage_id}`}>{stage.stage_id} · {publication.outcome}</h3><CapabilityNotice error={action.error} />
    {publication.simulation ? <p>{publication.simulation.counts.tests} tests, {publication.simulation.counts.failures} failures, {publication.simulation.counts.skipped} skipped</p> : null}
    {publication.lint ? <p>{publication.lint.errors} errors, {publication.lint.warnings} warnings</p> : null}
    {publication.advanced ? <><p>{publication.advanced.kind} · Native EDA evidence · No signoff · Does not establish simulation PASS.</p>
      <table className="data-table"><caption>Published native metrics</caption><thead><tr><th>Metric</th><th>Value</th></tr></thead><tbody>
        {Object.entries(publication.advanced.metrics).flatMap(([key, value]) => typeof value === "number" ? [[key, value] as const]
          : Object.entries(value).map(([child, n]) => [`${key}.${child}`, n] as const)).map(([key, value]) => <tr key={key}><td>{key}</td><td>{value}</td></tr>)}
      </tbody></table></> : null}
    <label>Filter {stage.stage_id} artifacts <input value={query} onChange={(e) => setQuery(e.target.value)} /></label>
    {action.busy ? <button type="button" onClick={() => request.current?.abort()}>Cancel download</button> : null}
    <div className="stack">{stageDownloads(publication).filter((ref) => `${ref.name} ${ref.filename}`.toLowerCase().includes(query.toLowerCase())).map((ref) => {
      const waveform = publication.simulation?.waveform?.name === ref.name && ref.name === "waveform";
      const resultsXml = publication.simulation?.result.name === ref.name && (ref.name === "results" || ref.filename === "results.xml");
      const schematic = publication.advanced?.kind === "netlist" && ref.name === "netlist_svg" &&
        publication.outputs.some(({ ref: output }) => output.name === ref.name);
      return <div key={ref.name} className="artifact-entry stack">
        <p><strong>{ref.filename}</strong> · {ref.size_bytes} bytes · Artifact version {ref.attempt.fence} · <code>{ref.checksum}</code></p><div className="row wrap">
        <button type="button" disabled={action.busy} onClick={() => void action.perform(() => load(ref), saveDownload)}>Download {ref.filename}</button>
        {waveform || schematic || resultsXml ? <button type="button" disabled={action.busy} onClick={() => {
          setPreview(null);
          void action.perform(() => open(ref), setPreview);
        }}>{waveform ? "View waveform" : resultsXml ? "View results.xml" : "View schematic"}</button> : null}
        {waveform ? <Link to={`${root}/runs/${id}/waveforms/${encodeURIComponent(stage.stage_id)}/${encodeURIComponent(ref.name)}?manifest=${version}`}>Open waveform page</Link> : null}
        </div></div>;
    })}</div>
    {preview?.kind === "vcd" ? <VcdWaveform trace={preview.trace} /> : null}
    {preview?.kind === "schematic" ? <SchematicImage blob={preview.blob} /> : null}
    {preview?.kind === "xml" ? <TestcaseTable report={preview.report} text={preview.text} /> : null}
  </section>;
}

function Manifest({ api, root, scope, id, version, expectedChecksum }: { api: WorkspaceClient; root: string; scope: SpaceRefV3; id: string; version: number; expectedChecksum?: string | null }) {
  const result = useAbortableLoad((signal) => loadManifest(api, scope, id, version, signal, expectedChecksum), [api, id, version, expectedChecksum]);
  const stages = result.data?.value.stages ?? [];
  const hasCoverage = stages.some((stage) => stage.stage_id === "coverage" || stageDownloads(stage.publication).some((ref) => /coverage/i.test(ref.name)));
  return <section className="stack" aria-label="Pinned manifest evidence"><CapabilityNotice error={result.error} onRetry={result.refresh} capability="Published manifest" />
    {result.loading ? <p role="status">Loading and verifying manifest…</p> : null}
    {result.data && !result.error && !result.loading ? <>
      <p>Manifest v{version} · Published state: {result.data.value.state} · SHA-256 byte verified · <code>{result.data.file.checksum}</code></p>
      <button type="button" onClick={() => saveDownload(result.data!.file)}>Download manifest v{version}</button>
      <p className="muted">Testcase rows are parsed only from checksum-verified results.xml. Assertion-level results are not published by this API.</p>
      <p className="muted">{hasCoverage ? "Coverage evidence is listed in the published stage artifacts." : "Coverage: not published for this run."}</p>
      <p className="muted">Coverage breakdown and mutation analysis are unavailable in the current manifest contract. Missing metrics are not zero.</p>
      {stages.map((stage) => <PublishedStage key={stage.stage_id} api={api} root={root} id={id} version={version} stage={stage} />)}
    </> : null}
  </section>;
}

function ReportResults({ api, root, id, run, pinnedVersion }: Pick<ReportViewProps, "api" | "root" | "id" | "pinnedVersion"> & { run: RunDetailData["run"] }) {
  const version = pinnedVersion ?? run.manifest?.version;
  return <section className="panel stack" aria-labelledby="report-results-heading">
    <h2 id="report-results-heading">Test results &amp; artifacts</h2>
    {pinnedVersion === null && run.manifest ? <Link to={`?manifest=${run.manifest.version}`}>Permalink to manifest v{run.manifest.version}</Link> : null}
    {pinnedVersion !== null ? <><p>Viewing pinned manifest v{pinnedVersion}; the workflow status above is current.</p>
      <Link to={`${root}/runs/${id}`}>View current run</Link></> : null}
    {version !== undefined ? <Manifest key={`${id}:${version}`} api={api} root={root} scope={run.scope} id={id} version={version}
      expectedChecksum={version === run.manifest?.version ? run.manifest.checksum : null} />
      : <p>{run.finished_at ? "No authoritative manifest has been published." : "No manifest has been published yet."}</p>}
  </section>;
}

export function ReportView(props: ReportViewProps) {
  const action = useAction();
  const run = props.detail.run;
  return <div className="report-view stack">
    <ReportStatus run={run} root={props.root} id={props.id} canManage={props.canManage} report={props.report} busy={action.busy}
      onCancel={() => void action.perform(() => props.api.cancel(props.id), props.onRefresh)} />
    <CapabilityNotice error={action.error} />
    <ReportDiagnostics {...props} />
    <ReportResults api={props.api} root={props.root} id={props.id} run={run} pinnedVersion={props.pinnedVersion} />
  </div>;
}
