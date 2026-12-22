import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";

import type { DownloadedArtifactV3, EnterpriseClient, ExecutionViewV3, ResourceRequestV3, SpaceRefV3 } from "../../api/enterprise";
import { ACTIVE_RUNS, type WorkspaceClient } from "../../api/workspace";
import { MAX_VCD_BYTES, parseVcd, type VcdTrace } from "../../lib/vcd";
import { VcdWaveform } from "../VcdWaveform";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useAction } from "../../hooks/useAction";
import { CapabilityNotice } from "../CapabilityNotice";
import { loadManifest, parseResultsXml, PREVIEW_LIMIT, stageDownloads, verifyDownload, type ManifestArtifact, type ManifestStage, type TestcaseReport } from "../../lib/reportEvidence";
import { TestcaseTable } from "./TestcaseTable";
import { ServerEvidence } from "./ServerEvidence";
import { ExecutionLogPanel } from "./ExecutionLogPanel";
import { RemoteExecutionLedgerPanel } from "./RemoteExecutionLedgerPanel";
import { SchematicCanvas } from "./SchematicCanvas";
import "./ReportConsole.css";

export type RunDetailData = Awaited<ReturnType<WorkspaceClient["run"]>>;

type Preview = { kind: "vcd"; trace: VcdTrace } | { kind: "schematic"; blob: Blob } | { kind: "xml"; text: string; report: TestcaseReport };

export interface ReportViewProps {
  api: WorkspaceClient;
  client: EnterpriseClient;
  scope: SpaceRefV3;
  root: string;
  id: string;
  detail: RunDetailData;
  stageId?: string;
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

function shortIdentity(value: string, width = 16) {
  return value.length > width ? `${value.slice(0, width)}…` : value;
}

/** 状态→色调：只影响呈现，不改变任何结论。与 .state-badge 的色板同一套语义。 */
function verdictTone(state: string): "is-ok" | "is-bad" | "is-warn" | "" {
  const value = state.toUpperCase();
  if (["PASSED", "SUCCEEDED"].includes(value)) return "is-ok";
  if (["FAILED", "BLOCKED", "TIMEOUT", "OOM", "INTERRUPTED"].includes(value)) return "is-bad";
  if (["QUEUED", "RUNNING", "CANCELING", "PENDING"].includes(value)) return "is-warn";
  return "";
}

function formatDuration(run: RunDetailData["run"]): string {
  if (!run.finished_at) return "Not finished";
  const ms = new Date(run.finished_at).getTime() - new Date(run.created_at).getTime();
  if (!Number.isFinite(ms) || ms < 0) return "—";
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds}s`;
  return `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
}

function ReportHero({ run, root, id, canManage, report, onCancel, busy, onOpenLedger }: {
  run: RunDetailData["run"]; root: string; id: string;
  canManage?: boolean; report?: boolean; onCancel: () => void; busy: boolean; onOpenLedger: () => void;
}) {
  return <section className="rc-hero" aria-labelledby="report-status-heading">
    <div className="rc-hero-top">
      <div className="rc-hero-title">
        <div className="rc-verdict-line">
          <span id="report-status-heading" className={`rc-verdict ${verdictTone(run.state)}`}>{run.state}</span>
          <strong className="rc-workflow-name">{run.workflow_id}@{run.workflow_version}</strong>
          <span className="muted">{formatDuration(run)}</span>
        </div>
        <p className="rc-run-context muted">
          Design <Link title={run.design_id} to={`${root}/designs/${run.design_id}/canvas`}>{shortIdentity(run.design_id, 8)}</Link>
          {" · "}Revision <Link title={run.design_revision_id} to={`${root}/designs/${run.design_id}/verify?revision=${encodeURIComponent(run.design_revision_id)}`}>{shortIdentity(run.design_revision_id, 8)}</Link>
        </p>
        {run.verification_task_id ? <p className="rc-run-context muted">
          Verification Task <Link aria-label={run.verification_task_id} title={run.verification_task_id} to={`${root}/designs/${run.design_id}/tasks/${encodeURIComponent(run.verification_task_id)}${run.verification_plan_version_id ? `?plan=${encodeURIComponent(run.verification_plan_version_id)}` : ""}`}>{shortIdentity(run.verification_task_id, 8)}</Link>
          {run.verification_plan_version ? ` · Plan v${run.verification_plan_version}` : ""}
        </p> : null}
      </div>
      <div className="rc-hero-actions">
        {run.verification_task_id ? <button type="button" className="button rc-ledger-trigger" onClick={onOpenLedger}>
          <span aria-hidden="true">◉</span> Execution ledger
        </button> : null}
        {run.manifest && !report ? <Link className="button button-primary" to={`${root}/reports/${id}?design=${encodeURIComponent(run.design_id)}&manifest=${run.manifest.version}`}>Open report</Link> : null}
        {report ? <Link className="button" to={`${root}/runs/${id}?design=${encodeURIComponent(run.design_id)}`}>View current run</Link> : null}
        {canManage !== false && ACTIVE_RUNS.has(run.state) && run.state !== "CANCELING" ? <button type="button" className="button" disabled={busy} onClick={onCancel}>Cancel run</button> : null}
      </div>
    </div>

    <details className="rc-disclosure rc-run-details">
      <summary>Run details <code title={id}>{shortIdentity(id, 8)}</code></summary>
      <dl className="rc-facts">
      <div className="rc-fact"><dt>Run ID</dt><dd><code title={id}>{id}</code></dd></div>
      <div className="rc-fact"><dt>Workspace</dt><dd>{run.scope.tenant} / {run.scope.project} / {run.scope.workspace}</dd></div>
      <div className="rc-fact"><dt>Runtime</dt><dd>{run.spec.runtime_profile}@{run.spec.runtime_profile_version}</dd></div>
      <div className="rc-fact"><dt>Requested</dt><dd>{formatResources(run.spec.requested_resources)}</dd></div>
      <div className="rc-fact"><dt>Approved</dt><dd>{formatResources(run.spec.approved_resources)}</dd></div>
      <div className="rc-fact"><dt>Submitted</dt><dd>{new Date(run.created_at).toLocaleString()}</dd></div>
      <div className="rc-fact"><dt>Finished</dt><dd>{run.finished_at ? new Date(run.finished_at).toLocaleString() : "Not finished"}</dd></div>
      <div className="rc-fact"><dt>Snapshot</dt><dd><code title={run.snapshot_hash}>{run.snapshot_hash}</code></dd></div>
      <div className="rc-fact"><dt>Binding</dt><dd><code title={run.binding_checksum}>{run.binding_checksum}</code></dd></div>
      <div className="rc-fact"><dt>Workflow SHA</dt><dd><code title={run.workflow_sha256}>{run.workflow_sha256}</code></dd></div>
      </dl>
    </details>

  </section>;
}

type JobHistoryProps = Pick<ReportViewProps, "api" | "client" | "scope" | "id" | "canManage"> & {
  jobId: string;
  state: string;
  reason: string | null;
  onChange: () => void;
};

function ToolCalls({ api, id, jobId, attemptId }: Pick<JobHistoryProps, "api" | "id" | "jobId"> & { attemptId: string }) {
  const calls = useAbortableLoad((signal) => api.calls(id, jobId, attemptId, signal), [api, id, jobId, attemptId]);
  return <div className="rc-job-history">
    <CapabilityNotice error={calls.error} onRetry={calls.refresh} capability="Tool executions" />
    {calls.loading && !calls.data ? <small role="status">Loading tool executions…</small> : null}
    {!calls.error && calls.data ? calls.data.length ? <ul className="rc-call-list">{calls.data.map((call) =>
      <li key={call.ordinal}>
        <code>{call.command_key}</code><span>{call.timed_out ? "timeout" : `exit ${call.exit_code}`}</span>
        <span>{call.duration_s}s</span><code title={call.image_id}>{shortIdentity(call.image_id)}</code>
      </li>)}</ul> : <small className="muted">No tool receipts were recorded for this attempt.</small> : null}
  </div>;
}

function ExecutionMetrics({ client, scope, executionId }: Pick<JobHistoryProps, "client" | "scope"> & { executionId: string }) {
  const { tenant, project, workspace } = scope;
  const metrics = useAbortableLoad(
    (signal) => client.executionMetrics({ tenant, project, workspace }, executionId, signal),
    [client, tenant, project, workspace, executionId],
  );
  return <div className="rc-job-history">
    <CapabilityNotice error={metrics.error} onRetry={metrics.refresh} capability="Execution metrics" />
    {metrics.loading && !metrics.data ? <small role="status">Loading metrics…</small> : null}
    {metrics.data && !metrics.error ? <dl className="rc-attempt-metrics">
      <div><dt>Sampled CPU peak</dt><dd>{metrics.data.highest_cpu_percent == null ? "—" : `${metrics.data.highest_cpu_percent}%`}</dd></div>
      <div><dt>Sampled memory peak</dt><dd>{metrics.data.highest_memory_mib == null ? "—" : `${metrics.data.highest_memory_mib} MiB`}</dd></div>
      <div><dt>Samples</dt><dd>{metrics.data.samples.length}</dd></div>
    </dl> : null}
  </div>;
}

function ContainerExecution({ client, scope, container, active, expanded }: Pick<JobHistoryProps, "client" | "scope"> & {
  container: ExecutionViewV3; active: boolean; expanded: boolean;
}) {
  const [showLogs, setShowLogs] = useState<boolean>();
  const [showMetrics, setShowMetrics] = useState(false);
  const logsOpen = showLogs ?? expanded;
  return <div className="rc-job-history rc-container-execution">
    <div className="rc-execution-bar">
      <span className="muted">
        Container <code title={container.execution_id}>{shortIdentity(container.execution_id, 8)}</code>
        {container.exit_code !== null ? ` · exit ${container.exit_code}` : ` · ${container.state}`}
        {container.oom_killed ? " · OOM killed" : ""}
      </span>
      <div className="rc-job-actions">
        {container.log_available || active ? <button type="button" className="button small"
          aria-expanded={logsOpen} onClick={() => setShowLogs(!logsOpen)}>Logs</button>
          : <small className="muted">No execution log recorded</small>}
        <button type="button" className="button small" aria-expanded={showMetrics} onClick={() => setShowMetrics(!showMetrics)}>Resources</button>
      </div>
    </div>
    {logsOpen && (container.log_available || active) ? <ExecutionLogPanel client={client} scope={scope}
      executionId={container.execution_id} active={active} compact /> : null}
    {showMetrics ? <ExecutionMetrics client={client} scope={scope} executionId={container.execution_id} /> : null}
    <details className="rc-disclosure">
      <summary>Container details</summary>
      <dl className="rc-facts">
        <div className="rc-fact"><dt>Execution</dt><dd><code>{container.execution_id}</code></dd></div>
        <div className="rc-fact"><dt>Container</dt><dd><code>{container.container_name} · {container.container_id}</code></dd></div>
        <div className="rc-fact"><dt>Image</dt><dd><code>{container.image_reference}</code></dd></div>
      </dl>
    </details>
  </div>;
}

type Attempt = Awaited<ReturnType<WorkspaceClient["job"]>>["attempts"][number];

function JobAttempt({ api, client, scope, id, jobId, state, reason, attempt, containers }: Omit<JobHistoryProps, "onChange"> & {
  attempt: Attempt; containers: ExecutionViewV3[];
}) {
  const [showCalls, setShowCalls] = useState(false);
  const outcome = attempt.outcome ?? attempt.state;
  const active = !attempt.historical && ACTIVE_RUNS.has(state);
  const automaticLog = !attempt.historical && verdictTone(outcome) === "is-bad"
    ? [...containers].reverse().find(container => container.log_available && container.exit_code !== 0)
      ?? [...containers].reverse().find(container => container.log_available)
    : undefined;
  return <details className="rc-attempt" open={!attempt.historical}>
    <summary>
      <strong>Attempt {attempt.attempt}</strong>
      <span className={`state-badge state-${outcome.toLowerCase()}`}>{outcome}</span>
      {attempt.historical ? <span className="muted">Previous attempt</span> : null}
    </summary>
    <div className="rc-job-history">
      {attempt.reason && (attempt.historical || attempt.reason !== reason) ? <p className="rc-attempt-reason">{attempt.reason}</p> : null}
      {containers.map(container => <ContainerExecution key={container.execution_id} client={client} scope={scope}
        container={container} active={active} expanded={container === automaticLog} />)}
      <div><button type="button" className="button small" aria-expanded={showCalls}
        onClick={() => setShowCalls(!showCalls)}>Tool executions</button></div>
      {showCalls ? <ToolCalls api={api} id={id} jobId={jobId} attemptId={attempt.attempt_id} /> : null}
    </div>
  </details>;
}

function JobHistory({ api, client, scope, id, jobId, state, reason, canManage, onChange }: JobHistoryProps) {
  const history = useAbortableLoad((signal) => api.job(id, jobId, signal), [api, id, jobId, state]);
  const action = useAction();
  const data = history.error ? null : history.data;
  const retryable = data?.job.state === "FINISHED" &&
    ["FAILED", "BLOCKED", "TIMEOUT", "OOM", "INTERRUPTED", "CANCELED"].includes(data.job.outcome ?? "");
  return <div className="rc-job-history">
    <CapabilityNotice error={history.error} onRetry={history.refresh} capability="Execution history" />
    <CapabilityNotice error={action.error} />
    {history.loading && !history.data ? <small role="status">Loading execution history…</small> : null}
    {data ? <>
      <div className="rc-execution-bar">
        <span className="muted">Job <code title={jobId}>{shortIdentity(jobId, 8)}</code> · {formatResources(data.job.approved)}</span>
        {canManage !== false && retryable ? <button type="button" className="button small" disabled={action.busy || history.loading}
          onClick={() => void action.perform(() => api.retry(id, jobId), () => { history.refresh(); onChange(); })}>Retry job</button> : null}
      </div>
      {data.attempts.length ? [...data.attempts].sort((a, b) => b.attempt - a.attempt).map(attempt =>
        <JobAttempt key={attempt.attempt_id} api={api} client={client} scope={scope} id={id} jobId={jobId} state={state}
          reason={reason} attempt={attempt} containers={data.containers.filter(container => container.attempt === attempt.attempt)} />
      ) : <small className="muted">No attempts recorded.</small>}
    </> : null}
  </div>;
}

function ReportDiagnostics(props: Omit<ReportViewProps, "pinnedVersion">) {
  const [selection, setSelection] = useState<string | null>();
  const selected = useRef<HTMLLIElement>(null);
  const panelId = useId();
  const stages = props.detail.stages;
  const failed = props.report ? undefined : stages.find(stage => stage.job_id && verdictTone(stage.state) === "is-bad");
  const openStage = selection !== undefined ? selection : props.stageId ?? failed?.stage_id;
  useEffect(() => {
    selected.current?.scrollIntoView?.({ block: "nearest" });
  }, [props.stageId, props.id]);
  return <section className="rc-panel rc-timeline" aria-labelledby={`${panelId}-heading`}>
    <header className="rc-panel-head"><h2 id={`${panelId}-heading`}>Stages</h2></header>
    <div className="rc-panel-body">
      {stages.length ? <ol className="rc-stage-list">{stages.map((stage, index) => {
        const expanded = openStage === stage.stage_id && !!stage.job_id;
        const target = `${panelId}-stage-${index}`;
        const edges = props.detail.workflow.edges.filter(edge => edge.downstream_id === stage.stage_id);
        return <li key={stage.stage_id} className="rc-stage-item"
          aria-current={stage.stage_id === props.stageId ? "step" : undefined} ref={stage.stage_id === props.stageId ? selected : null}>
          <div className="rc-stage-row">
            <span className={`rc-stage-dot ${verdictTone(stage.state)}`} aria-hidden="true" />
            <div className="rc-stage-main">
              <strong>{stage.stage_id}{stage.kind !== stage.stage_id ? ` · ${stage.kind}` : ""}</strong>
              {stage.reason ? <small title={stage.reason}>{stage.reason}</small> : null}
            </div>
            <span className={`state-badge state-${stage.state.toLowerCase()}`}>{props.report ? "Stage · " : ""}{stage.state}</span>
            {stage.job_id ? <button type="button" className="button small" aria-expanded={expanded} aria-controls={target}
              aria-label={`${expanded ? "Hide" : "Show"} ${stage.stage_id} diagnostics`}
              onClick={() => setSelection(expanded ? null : stage.stage_id)}>{expanded ? "Hide" : "Details"}</button> : null}
          </div>
          {edges.length ? <details className="rc-disclosure"><summary>Stage inputs</summary>
            {edges.map(edge => <p key={edge.input_name} className="rc-stage-edges">Input {edge.input_name} ← {edge.upstream_id}.{edge.output_name} ({edge.required ? "required" : "optional"})</p>)}
          </details> : null}
          {stage.job_id ? <div id={target} className="rc-stage-body" hidden={!expanded}>
            {expanded ? <>
              <JobHistory api={props.api} client={props.client} scope={props.scope} id={props.id} jobId={stage.job_id}
                state={stage.state} reason={stage.reason} canManage={props.canManage} onChange={props.onRefresh} />
            </> : null}
          </div> : null}
        </li>;
      })}</ol> : <p className="muted">No workflow stage diagnostics have been published.</p>}
    </div>
  </section>;
}

function PublishedStage({ api, root, id, version, stage }: { api: WorkspaceClient; root: string; id: string; version: number; stage: ManifestStage }) {
  const action = useAction();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [query, setQuery] = useState("");
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  const publication = stage.publication;
  if (!publication) return <section className="rc-panel"><div className="rc-panel-body"><h3 style={{ margin: 0 }}>{stage.stage_id} · {stage.state}</h3><p className="muted" style={{ margin: 0 }}>{stage.reason || "No native evidence was published for this stage."}</p></div></section>;
  const downloads = stageDownloads(publication);
  const schematic = publication.advanced?.kind === "netlist"
    ? publication.outputs.find(({ ref }) => ref.name === "netlist_svg")?.ref
    : undefined;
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
  function showPreview(ref: ManifestArtifact) {
    setPreview(null);
    void action.perform(() => open(ref), setPreview);
  }
  const files = <>
    <label className="rc-artifact-filter">Filter {stage.stage_id} artifacts
      <input value={query} onChange={(e) => setQuery(e.target.value)} /></label>
    <div className="rc-artifact-list">{downloads.filter((ref) => `${ref.name} ${ref.filename}`.toLowerCase().includes(query.toLowerCase())).map((ref) => {
      const waveform = publication.simulation?.waveform?.name === ref.name && ref.name === "waveform";
      const resultsXml = publication.simulation?.result.name === ref.name && (ref.name === "results" || ref.filename === "results.xml");
      return <div key={ref.name} className="rc-artifact">
        <div className="rc-artifact-head"><strong>{ref.filename}</strong>
          <span className="rc-artifact-meta">{ref.size_bytes} bytes · v{ref.attempt.fence} · <code title={ref.checksum}>{shortIdentity(ref.checksum, 19)}</code></span></div>
        <div className="rc-artifact-actions">
          <button type="button" className="button small" disabled={action.busy} onClick={() => void action.perform(() => load(ref), saveDownload)}>Download {ref.filename}</button>
          {waveform || resultsXml ? <button type="button" className="button small" disabled={action.busy}
            onClick={() => showPreview(ref)}>{waveform ? "View waveform" : "View results.xml"}</button> : null}
          {waveform ? <Link to={`${root}/runs/${id}/waveforms/${encodeURIComponent(stage.stage_id)}/${encodeURIComponent(ref.name)}?manifest=${version}`}>Open waveform page</Link> : null}
        </div>
      </div>;
    })}</div>
  </>;
  return <section className="rc-panel" aria-labelledby={`stage-${stage.stage_id}`}>
    <header className="rc-panel-head">
      <div><h2 id={`stage-${stage.stage_id}`}>{stage.stage_id} · {publication.outcome}</h2>
        {publication.simulation && <p className="rc-hint">{`${publication.simulation.counts.tests} tests, ${publication.simulation.counts.failures} failures, ${publication.simulation.counts.skipped} skipped`}</p>}
        {schematic && typeof publication.advanced?.metrics.cells === "number" ? <span className="rc-hint">{publication.advanced.metrics.cells} cells</span> : null}
      </div>
      {schematic ? <button type="button" className="button button-primary small" disabled={action.busy}
        onClick={() => preview?.kind === "schematic" ? setPreview(null) : showPreview(schematic)}>
        {preview?.kind === "schematic" ? "Close schematic" : "View schematic"}
      </button> : null}
    </header>
    <div className="rc-panel-body">
      <CapabilityNotice error={action.error} />
      {publication.remote_execution_id && publication.simulation && "provider_version_id" in publication.simulation ? <div className="rc-evidence-meta rc-remote-execution">
        <span className="badge badge-info">Remote Cocotb</span>
        <span>Ledger <code title={publication.remote_execution_id}>{shortIdentity(publication.remote_execution_id)}</code></span>
        <span>Provider version <code title={publication.simulation.provider_version_id}>{shortIdentity(publication.simulation.provider_version_id)}</code></span>
        <span>Collect receipt #{publication.simulation.collect_receipt_seq}</span>
        <span>Input <code title={publication.simulation.input_digest}>{shortIdentity(publication.simulation.input_digest, 24)}</code></span>
        <span>results.xml parsed · {publication.simulation.counts.tests}/{publication.simulation.expected_tests} tests · {publication.simulation.counts.failures} failures · {publication.simulation.counts.skipped} skipped</span>
      </div> : null}
      {publication.lint ? <p className="muted" style={{ margin: 0 }}>{publication.lint.errors} errors, {publication.lint.warnings} warnings</p> : null}
      {publication.advanced && !schematic ? <><p className="muted" style={{ margin: 0 }}>{publication.advanced.kind} · Native EDA evidence · No signoff · Does not establish simulation PASS.</p>
        <div className="table-scroll"><table className="data-table"><caption>Published native metrics</caption><thead><tr><th>Metric</th><th>Value</th></tr></thead><tbody>
          {Object.entries(publication.advanced.metrics).flatMap(([key, value]) => typeof value === "number" ? [[key, value] as const]
            : Object.entries(value).map(([child, n]) => [`${key}.${child}`, n] as const)).map(([key, value]) => <tr key={key}><td>{key}</td><td>{value}</td></tr>)}
        </tbody></table></div></> : null}
      {action.busy ? <button type="button" className="button small" onClick={() => request.current?.abort()}>Cancel download</button> : null}
      {preview?.kind === "schematic" ? <SchematicCanvas blob={preview.blob} /> : null}
      {schematic ? <details className="rc-disclosure rc-report-extra">
        <summary>Artifacts · {downloads.length}</summary>{files}
      </details> : files}
      {preview?.kind === "vcd" ? <VcdWaveform trace={preview.trace} /> : null}
      {preview?.kind === "xml" ? <TestcaseTable report={preview.report} text={preview.text} /> : null}
    </div>
  </section>;
}

function Manifest({ api, root, scope, id, version, expectedChecksum, report, stageId }: {
  api: WorkspaceClient; root: string; scope: SpaceRefV3; id: string; version: number;
  expectedChecksum?: string | null; report?: boolean; stageId?: string;
}) {
  const result = useAbortableLoad((signal) => loadManifest(api, scope, id, version, signal, expectedChecksum), [api, id, version, expectedChecksum]);
  const [selection, setSelection] = useState<string>();
  const stages = result.data?.value.stages ?? [];
  const selected = stages.find(stage => stage.stage_id === (selection ?? stageId))
    ?? stages.find(stage => verdictTone(stage.state) === "is-bad" && (report || stage.publication))
    ?? stages.find(stage => stage.publication?.advanced?.kind === "netlist")
    ?? stages.find(stage => stage.publication?.simulation)
    ?? stages.find(stage => stage.publication)
    ?? stages[0];
  return <section className="rc-subresource" aria-label="Pinned manifest evidence"><CapabilityNotice error={result.error} onRetry={result.refresh} capability="Published manifest" />
    {result.loading ? <p role="status">Loading and verifying manifest…</p> : null}
    {result.data && !result.error && !result.loading ? <>
      <div className="rc-evidence-meta">
        <span className="badge badge-info">Manifest v{version}</span>
        <span>Published state: {result.data.value.state}</span>
        <span>SHA-256 byte verified</span>
        <code className="rc-manifest-checksum" title={result.data.file.checksum ?? undefined}>{result.data.file.checksum}</code>
        <button type="button" className="button small" onClick={() => saveDownload(result.data!.file)}>Download manifest v{version}</button>
      </div>
      {stages.length > 1 ? <div className="rc-evidence-stages" role="group" aria-label="Evidence stages">
        {stages.map(stage => <button key={stage.stage_id} type="button" className="rc-evidence-stage"
          aria-pressed={selected?.stage_id === stage.stage_id} title={`${stage.stage_id} · ${stage.state}`}
          onClick={() => setSelection(stage.stage_id)}>
          <span className={`rc-stage-dot ${verdictTone(stage.state)}`} aria-hidden="true" />
          {stage.stage_id}<span className="sr-only"> · {stage.state}</span>
        </button>)}
      </div> : null}
      {selected ? <PublishedStage key={selected.stage_id} api={api} root={root} id={id} version={version} stage={selected} /> : null}
    </> : null}
  </section>;
}

function ReportResults({ api, root, scope, id, run, pinnedVersion, report, stageId }: Pick<ReportViewProps, "api" | "root" | "scope" | "id" | "pinnedVersion" | "report" | "stageId"> & { run: RunDetailData["run"] }) {
  const version = pinnedVersion ?? run.manifest?.version;
  return <section className="rc-panel" aria-labelledby="report-results-heading">
    <header className="rc-panel-head">
      <div><h2 id="report-results-heading">Results &amp; artifacts</h2></div>
      {pinnedVersion === null && run.manifest ? <Link className="button small" to={`?manifest=${run.manifest.version}`}>Permalink to manifest v{run.manifest.version}</Link> : null}
    </header>
    <div className="rc-panel-body">
      {pinnedVersion !== null && pinnedVersion !== run.manifest?.version ? <p className="muted" style={{ margin: 0 }}>Viewing archived evidence from v{pinnedVersion}.{" "}
        {!report && <Link to={`${root}/runs/${id}`}>View current run</Link>}</p> : null}
      {version !== undefined ? <Manifest key={`${id}:${version}:${stageId ?? ""}`} api={api} root={root} scope={scope} id={id} version={version} report={report} stageId={stageId}
        expectedChecksum={version === run.manifest?.version ? run.manifest.checksum : null} />
        : <p className="muted" style={{ margin: 0 }}>{run.finished_at ? "No authoritative manifest has been published." : "No manifest has been published yet."}</p>}
      <details className="rc-disclosure rc-report-extra">
        <summary>Analysis &amp; availability</summary>
        <ServerEvidence api={api} root={root} id={id} version={version ?? null} />
      </details>
    </div>
  </section>;
}

export function ReportView(props: ReportViewProps) {
  const action = useAction();
  const run = props.detail.run;
  const [ledgerOpen, setLedgerOpen] = useState(false);
  return <div className={`report-console report-view${props.report ? "" : " rc-run-view"}`}>
    <ReportHero run={run} root={props.root} id={props.id} canManage={props.canManage} report={props.report} busy={action.busy}
      onCancel={() => void action.perform(() => props.api.cancel(props.id), props.onRefresh)} onOpenLedger={() => setLedgerOpen(true)} />
    <CapabilityNotice error={action.error} />
    {!props.report ? <ReportDiagnostics key={props.id} {...props} /> : null}
    <ReportResults api={props.api} root={props.root} scope={props.scope} id={props.id} run={run} pinnedVersion={props.pinnedVersion} report={props.report} stageId={props.stageId} />
    {props.report && props.detail.stages.length ? <details className="rc-disclosure rc-report-extra">
      <summary>Stage diagnostics</summary><ReportDiagnostics {...props} />
    </details> : null}
    <RemoteExecutionLedgerPanel api={props.api} runId={props.id} runState={run.state}
      manifestVersion={run.manifest?.version ?? null} open={ledgerOpen} onClose={() => setLedgerOpen(false)} />
  </div>;
}
